import type { Page } from "@playwright/test";
import { env } from "./env";

// Refuse to run against anything that looks like production. This runs once in global setup.
export async function refuseProduction(): Promise<void> {
  const reasons: string[] = [];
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
  const allowed = (status: number, path: string): boolean => allow.some((a) => a.status === status && a.path.test(path));
  page.on("console", (msg) => {
    if (msg.type() !== "error") return;
    // Chromium logs every failed fetch as a console error; one the test allowed is not a finding.
    const failed = /^Failed to load resource: the server responded with a status of (\d+)/.exec(msg.text());
    const url = msg.location().url;
    if (failed && url && allowed(Number(failed[1]), new URL(url).pathname)) return;
    findings.push({ kind: "console", detail: msg.text() });
  });
  page.on("pageerror", (err) => findings.push({ kind: "console", detail: `pageerror: ${err.message}` }));
  page.on("response", (res) => {
    const status = res.status();
    if (status < 400) return;
    const path = new URL(res.url()).pathname;
    if (!allowed(status, path)) findings.push({ kind: "response", detail: `${res.request().method()} ${path} -> ${status}` });
  });
  return { findings, allow };
}
