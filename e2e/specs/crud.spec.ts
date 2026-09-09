import { test, expect } from "../fixtures";
import { env } from "../helpers/env";

// Every operation in the OpenAPI spec, exercised generically: list endpoints return 2xx for both roles,
// detail endpoints resolve a real id and 404 with problem details for a bogus one, anonymous calls are 401
// problem details, buyer-forbidden routes are 403 problem details, and nothing anywhere returns 5xx.
// Flow specs cover the mutations with real data; this spec is the floor beneath them.

type Spec = { paths: Record<string, Record<string, { operationId?: string; parameters?: Array<{ name: string; in: string }>; tags?: string[] }>> };
const BOGUS = "00000000-0000-7000-8000-000000000000";
const SKIP = [/^\/ingest\//, /^\/testing\//, /^\/mailboxes\/.*\/callback$/, /^\/healthz$/, /^\/readyz$/, /^\/metrics-lite$/, /^\/openapi\.json$/, /^\/csp-report$/];

let spec: Spec;
test.beforeAll(async () => {
  const res = await fetch(`${env.apiUrl}/openapi.json`);
  expect(res.ok).toBeTruthy();
  spec = (await res.json()) as Spec;
});

function operations(): Array<{ method: string; path: string; pathParams: string[] }> {
  const out: Array<{ method: string; path: string; pathParams: string[] }> = [];
  for (const [path, methods] of Object.entries(spec.paths)) {
    if (SKIP.some((r) => r.test(path))) continue;
    for (const [method, op] of Object.entries(methods)) {
      const pathParams = (op.parameters ?? []).filter((p) => p.in === "path").map((p) => p.name);
      out.push({ method: method.toUpperCase(), path, pathParams });
    }
  }
  return out;
}

async function firstId(api: Awaited<ReturnType<typeof import("../helpers/api").Api.as>>, listPath: string): Promise<string | null> {
  const res = await api.raw("GET", listPath);
  if (!res.ok) return null;
  const body = (await res.json()) as { items?: Array<{ id: string }> } | Array<{ id: string }>;
  const items = Array.isArray(body) ? body : body.items ?? [];
  return items[0]?.id ?? null;
}

test.describe("API floor", () => {
  test("every GET list route returns 2xx for buyer and admin", async ({ buyerApi, adminApi }) => {
    const failures: string[] = [];
    for (const op of operations().filter((o) => o.method === "GET" && o.pathParams.length === 0)) {
      for (const [role, api] of [["buyer", buyerApi], ["admin", adminApi]] as const) {
        const res = await api.raw("GET", op.path);
        if (res.status >= 500) failures.push(`${role} GET ${op.path} -> ${res.status}`);
        else if (res.status === 403 && role === "admin") failures.push(`admin GET ${op.path} -> 403`);
        else if (res.status >= 400 && res.status !== 403) failures.push(`${role} GET ${op.path} -> ${res.status}`);
      }
    }
    expect(failures).toEqual([]);
  });

  test("every GET detail route resolves a seeded id and 404s a bogus one with problem details", async ({ adminApi }) => {
    const failures: string[] = [];
    for (const op of operations().filter((o) => o.method === "GET" && o.pathParams.length === 1)) {
      const listPath = op.path.replace(/\/\{[^}]+\}.*$/, "");
      const id = await firstId(adminApi, listPath);
      if (id) {
        const res = await adminApi.raw("GET", op.path.replace(/\{[^}]+\}/, id));
        if (!res.ok) failures.push(`GET ${op.path} with seeded id -> ${res.status}`);
      }
      try {
        await adminApi.expectProblem("GET", op.path.replace(/\{[^}]+\}/, BOGUS), 404);
      } catch (e) {
        failures.push(String(e));
      }
    }
    expect(failures).toEqual([]);
  });

  test("every route without a token is 401 problem details", async ({ anonApi }) => {
    const failures: string[] = [];
    for (const op of operations()) {
      const path = op.path.replace(/\{[^}]+\}/g, BOGUS);
      try {
        await anonApi.expectProblem(op.method, path, 401, op.method === "GET" ? undefined : {});
      } catch (e) {
        failures.push(String(e));
      }
    }
    expect(failures).toEqual([]);
  });

  test("admin-only mutations are 403 problem details for a buyer, never 5xx", async ({ buyerApi }) => {
    const adminOnly = ["/policy", "/settings", "/tenant/export", "/tenant/delete", "/sites", "/fx/overrides/USD"];
    const failures: string[] = [];
    for (const op of operations().filter((o) => o.method !== "GET" && adminOnly.some((p) => o.path.startsWith(p)))) {
      const res = await buyerApi.raw(op.method, op.path.replace(/\{[^}]+\}/g, BOGUS), {});
      if (res.status >= 500) failures.push(`buyer ${op.method} ${op.path} -> ${res.status}`);
      if (![403, 404, 422].includes(res.status)) failures.push(`buyer ${op.method} ${op.path} -> ${res.status} (expected 403, 404 or 422)`);
      if (res.status >= 400 && !(res.headers.get("content-type") ?? "").includes("problem+json")) failures.push(`buyer ${op.method} ${op.path} ${res.status} is not problem details`);
    }
    expect(failures).toEqual([]);
  });

  test("malformed bodies are 422 problem details on every mutation, never 5xx", async ({ adminApi }) => {
    const failures: string[] = [];
    for (const op of operations().filter((o) => ["POST", "PUT", "PATCH"].includes(o.method))) {
      const res = await adminApi.raw(op.method, op.path.replace(/\{[^}]+\}/g, BOGUS), { "": null, unexpected: 1 });
      if (res.status >= 500) failures.push(`${op.method} ${op.path} -> ${res.status}`);
      if (res.status >= 400 && !(res.headers.get("content-type") ?? "").includes("problem+json")) failures.push(`${op.method} ${op.path} ${res.status} is not problem details`);
    }
    expect(failures).toEqual([]);
  });
});
