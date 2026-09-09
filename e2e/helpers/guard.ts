import type { Page } from "@playwright/test";
import { env } from "./env";

// Refuse to run against anything that looks like production. This runs once in global setup.
export async function refuseProduction(): Promise<void> {
  const reasons: string[] = [];
  if (env.clerkPublishableKey.startsWith("pk_live_")) reasons.push("Clerk publishable key is a live key");
  if (/(^|\.)ledgercross\.(com|ai)$/.test(new URL(env.webUrl).hostname) && !/staging/.test(env.webUrl)) reasons.push(`web URL looks like production: ${env.webUrl}`);
  if (process.env.ENV === "production" || process.env.DOPPLER_CONFIG === "prd") reasons.push("environment is production");
  // The testing router exists only on local and staging (issue 143). Its absence means production or a broken stack.
  const ping = await fetch(`${env.apiUrl}/testing/ping`).catch(() => null);
  if (!ping) reasons.push(`API not reachable at ${env.apiUrl}`);
  else if (ping.status === 404) reasons.push("API has no /testing router: this is production or ENV is not local|staging");
  else if (!ping.ok) reasons.push(`/testing/ping returned ${ping.status}`);
  if (reasons.length) throw new Error(`e2e refused to run:\n- ${reasons.join("\n- ")}`);
}

export type NetworkFinding = { kind: "console" | "response"; detail: string };

// Attach to a page: collects console errors and every response with status 400 or above.
// Tests may allow specific statuses on specific paths for deliberate negative cases.
export function watchPage(page: Page, allow: Array<{ status: number; path: RegExp }> = []): { findings: NetworkFinding[]; allow: typeof allow } {
  const findings: NetworkFinding[] = [];
  page.on("console", (msg) => {
    if (msg.type() === "error") findings.push({ kind: "console", detail: msg.text() });
  });
  page.on("pageerror", (err) => findings.push({ kind: "console", detail: `pageerror: ${err.message}` }));
  page.on("response", (res) => {
    const status = res.status();
    if (status < 400) return;
    const path = new URL(res.url()).pathname;
    const allowed = allow.some((a) => a.status === status && a.path.test(path));
    if (!allowed) findings.push({ kind: "response", detail: `${res.request().method()} ${path} -> ${status}` });
  });
  return { findings, allow };
}
