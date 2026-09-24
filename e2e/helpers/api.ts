import { createHmac } from "node:crypto";
import { env, type Role } from "./env";
import { roleToken } from "./session";

export type Problem = { type: string; title: string; status: number; detail?: string; instance?: string };

export class Api {
  // `token` is resolved per request, not per test: a long spec outlives the JWT's TTL.
  constructor(private readonly token: (() => Promise<string>) | null) {}

  static async as(role: Role): Promise<Api> {
    await roleToken(role);
    return new Api(() => roleToken(role));
  }

  static anonymous(): Api {
    return new Api(null);
  }

  async raw(method: string, path: string, body?: unknown, headers: Record<string, string> = {}): Promise<Response> {
    const h: Record<string, string> = { accept: "application/json", ...headers };
    if (this.token) h.authorization = `Bearer ${await this.token()}`;
    if (body !== undefined && !(body instanceof FormData)) h["content-type"] = "application/json";
    return fetch(`${env.apiUrl}${path}`, { method, headers: h, body: body instanceof FormData ? body : body === undefined ? undefined : JSON.stringify(body) });
  }

  // Expects a 2xx and returns the JSON body. Anything else throws with the problem details.
  async json<T = unknown>(method: string, path: string, body?: unknown): Promise<T> {
    const res = await this.raw(method, path, body);
    if (!res.ok) throw new Error(`${method} ${path} -> ${res.status}: ${await res.text()}`);
    return (await res.json()) as T;
  }

  // Expects a specific 4xx and asserts it is an RFC 9457 problem details response.
  async expectProblem(method: string, path: string, status: number, body?: unknown): Promise<Problem> {
    const res = await this.raw(method, path, body);
    if (res.status !== status) throw new Error(`${method} ${path} expected ${status}, got ${res.status}: ${await res.text()}`);
    const ct = res.headers.get("content-type") ?? "";
    if (!ct.includes("application/problem+json")) throw new Error(`${method} ${path} ${status} is not problem details (content-type ${ct})`);
    const p = (await res.json()) as Problem;
    for (const k of ["type", "title", "status"]) if (!(k in p)) throw new Error(`${method} ${path} problem details missing ${k}`);
    return p;
  }

  // Drains the worker synchronously through the test-only router (issue 143). Never sleeps.
  async runJobs(): Promise<void> {
    await this.json("POST", "/testing/run-jobs");
  }
}

// Posts a raw .eml as the Cloudflare email worker would, signed with the shared HMAC secret.
export async function ingestEmail(raw: Buffer, recipient = env.ingestAddress): Promise<Response> {
  if (!env.ingestHmacSecret || !recipient) throw new Error("e2e: E2E_INGEST_HMAC_SECRET and E2E_INGEST_ADDRESS are required for email flows");
  const sig = createHmac("sha256", env.ingestHmacSecret).update(raw).digest("hex");
  const form = new FormData();
  form.set("recipient", recipient);
  form.set("raw", new Blob([new Uint8Array(raw)], { type: "message/rfc822" }), "message.eml");
  return fetch(`${env.apiUrl}/ingest/email`, { method: "POST", headers: { "x-ingest-signature": `sha256=${sig}` }, body: form });
}

// Puts the Harbor Fresh tenant back to exactly the seed through the local and staging testing router.
export async function freshSeed(): Promise<void> {
  const res = await fetch(`${env.apiUrl}/testing/reseed`, { method: "POST" });
  if (res.status !== 204) throw new Error(`e2e: POST /testing/reseed returned ${res.status}: ${await res.text()}`);
}

export function unique(prefix: string): string {
  return `${prefix}-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 6)}`;
}
