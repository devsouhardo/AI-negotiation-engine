import { chromium, type Browser, type Page, type Response } from "@playwright/test";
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

export async function signInWith(page: Page, email: string, password: string, org?: string): Promise<void> {
  await page.goto("/sign-in");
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

export async function signIn(page: Page, role: Role): Promise<void> {
  const a = account(role);
  await signInWith(page, a.email, a.password, a.org);
  if (role === "noOrg") await page.getByTestId("not-provisioned").waitFor();
  else await page.getByTestId("app-shell").waitFor();
}

export async function sessionToken(page: Page): Promise<string> {
  // The jwt plugin's /token endpoint mints a short-lived JWT for the session cookie, same as authClient.token().
  const token = await page.evaluate(async () => {
    const res = await fetch("/api/auth/token", { credentials: "include" });
    if (!res.ok) return null;
    const body = (await res.json()) as { token?: string };
    return body.token ?? null;
  });
  if (!token) throw new Error("e2e: no session token from /api/auth/token");
  return token;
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
    const token = await sessionToken(page);
    await context.storageState({ path: statePath(role) });
    await writeFile(path.join(AUTH_DIR, `${role}.token`), token);
    await context.close();
  }
  await browser?.close();
}

export async function readToken(role: Role): Promise<string> {
  return (await readFile(path.join(AUTH_DIR, `${role}.token`), "utf8")).trim();
}
