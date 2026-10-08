import { chromium, request, type Browser, type Page, type Response } from "@playwright/test";
import { mkdir, readFile, stat, writeFile } from "node:fs/promises";
import path from "node:path";
import { account, env, hasRole, type Role } from "./env";

// Real sign-in through the app's sign-in screen (Better Auth), once per role, saved as storage state. Every other spec loads the state.
// A dedicated spec (specs/auth.spec.ts) proves the sign-in flow itself; this helper only pays the cost once.
const AUTH_DIR = path.resolve(import.meta.dirname, "..", ".auth");
const MAX_AGE_MS = 6 * 60 * 60 * 1000;
export const ALL_ROLES: Role[] = ["buyer", "admin", "otherAdmin", "operator", "noOrg"];

export function statePath(role: Role): string {
  return path.join(AUTH_DIR, `${role}.json`);
}

// The auth service keeps Better Auth's default limit on POST /sign-in/*: 3 per IP, and the count only
// resets after 10 s without a sign-in. Global setup signs in five roles and some specs sign in again, so
// this mirrors the rule and waits out the quiet window before a fourth sign-in. The log lives next to the
// saved sessions so global setup and the test worker (separate processes) share it.
const PACE_LOG = path.join(AUTH_DIR, "sign-in-pace.json");
const SIGN_IN_WINDOW_MS = 10_000;
const SIGN_INS_PER_WINDOW = 3;

export async function paceSignIn(): Promise<void> {
  const log = (await readFile(PACE_LOG, "utf8")
    .then((raw) => JSON.parse(raw) as { count: number; last: number })
    .catch(() => null)) ?? { count: 0, last: 0 };
  // 500 ms of slack for clock and request latency between this process and the auth service.
  const quietAt = log.last + SIGN_IN_WINDOW_MS + 500;
  if (Date.now() >= quietAt) log.count = 0;
  else if (log.count >= SIGN_INS_PER_WINDOW) {
    await new Promise((resolve) => setTimeout(resolve, quietAt - Date.now()));
    log.count = 0;
  }
  await mkdir(AUTH_DIR, { recursive: true });
  await writeFile(PACE_LOG, JSON.stringify({ count: log.count + 1, last: Date.now() }));
}

export async function submitSignIn(page: Page, email: string, password: string, org?: string): Promise<void> {
  await paceSignIn();
  await page.getByLabel(/email|identifier/i).fill(email);
  await page.getByRole("button", { name: /continue/i }).click();
  await page.getByLabel(/password/i).fill(password);
  await page.getByRole("button", { name: /continue|sign in/i }).click();
  if (org) {
    // Organization selection appears when the user belongs to several orgs, or once on first sign-in.
    const orgChoice = page.getByRole("button", { name: org });
    if (await orgChoice.isVisible({ timeout: 5_000 }).catch(() => false)) await orgChoice.click();
  }
  await page.waitForURL((u) => !/sign-in|sign-up/.test(u.pathname), { timeout: 30_000 });
}

export async function signInWith(page: Page, email: string, password: string, org?: string): Promise<void> {
  await page.goto("/sign-in");
  await submitSignIn(page, email, password, org);
}

export async function signIn(page: Page, role: Role): Promise<void> {
  const a = account(role);
  await signInWith(page, a.email, a.password, a.org);
  if (role === "noOrg") await page.getByTestId("not-provisioned").waitFor();
  else await page.getByTestId("app-shell").waitFor();
}

// The API takes a short-lived JWT (AUTH_JWT_TTL; 60 s in Doppler dev), so a token saved at global setup
// goes stale mid-suite. Mint it from the role's saved session cookies through the jwt plugin's /token
// endpoint (same as authClient.token()) and reuse it until 15 s before it expires.
const tokens = new Map<Role, { token: string; expiresAt: number }>();

export async function roleToken(role: Role): Promise<string> {
  const cached = tokens.get(role);
  if (cached && cached.expiresAt - Date.now() > 15_000) return cached.token;
  const context = await request.newContext({ baseURL: env.webUrl, storageState: statePath(role) });
  try {
    const res = await context.get("/api/auth/token");
    if (!res.ok()) throw new Error(`e2e: /api/auth/token for ${role} returned ${res.status()}: ${await res.text()}`);
    const { token } = (await res.json()) as { token: string };
    const payload = token.split(".")[1] ?? "";
    const { exp } = JSON.parse(Buffer.from(payload, "base64url").toString("utf8")) as { exp: number };
    tokens.set(role, { token, expiresAt: exp * 1000 });
    return token;
  } finally {
    await context.dispose();
  }
}

async function fresh(role: Role): Promise<boolean> {
  try {
    const s = await stat(statePath(role));
    return Date.now() - s.mtimeMs < MAX_AGE_MS;
  } catch {
    return false;
  }
}

// Mints a session for every role that has credentials. Roles without credentials are skipped and their
// specs skip themselves, so a minimal stack (buyer and admin only) still runs the core suite.
export async function ensureSessions(roles: Role[] = ALL_ROLES): Promise<void> {
  await mkdir(AUTH_DIR, { recursive: true });
  let browser: Browser | null = null;
  for (const role of roles) {
    if (!hasRole(role) || (await fresh(role))) continue;
    browser ??= await chromium.launch();
    const context = await browser.newContext({ baseURL: env.webUrl });
    const page = await context.newPage();
    const authFailures: Array<Promise<string>> = [];
    page.on("response", (response: Response) => {
      const url = new URL(response.url());
      if (response.status() < 400 || !url.pathname.startsWith("/api/auth/")) return;
      const summary = `${response.request().method()} ${url.pathname} -> ${response.status()}`;
      authFailures.push(
        response
          .text()
          .then((body) => `${summary}: ${body}`)
          .catch(() => summary),
      );
    });
    try {
      await signIn(page, role);
    } catch (error) {
      const alert = page.getByRole("alert");
      const visibleError = (await alert.isVisible().catch(() => false))
        ? ((await alert.textContent())?.trim() ?? "<empty>")
        : "<none>";
      const responseErrors = (await Promise.all(authFailures)).join(" | ") || "<none>";
      const reason = error instanceof Error ? error.message : String(error);
      throw new Error(
        `e2e: sign-in failed for ${role} at ${page.url()}; visible auth error: ${visibleError}; auth response errors: ${responseErrors}; ${reason}`,
      );
    }
    await context.storageState({ path: statePath(role) });
    await context.close();
  }
  await browser?.close();
}
