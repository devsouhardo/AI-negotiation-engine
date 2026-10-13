import { test, expect, request } from "@playwright/test";
import { env } from "../helpers/env";
import { statePath } from "../helpers/session";

// The auth service is not in the API's OpenAPI, so the contract fuzz never reached it, and a malformed
// invitation id was a 500 from Postgres (#656). This sends malformed ids to every organization and session
// endpoint that takes one, as the signed-in admin, against the real service and database (#675).
// Endpoints that act without an id (delete, leave, invite, sign-out) are left out, and update carries no data: this runs on the
// shared admin session, and only a malformed id is ever sent, so nothing can match a real row.

type Endpoint = { method: "GET" | "POST"; path: string; field: string; rest?: Record<string, unknown> };

const ENDPOINTS: Endpoint[] = [
  { method: "POST", path: "/organization/set-active", field: "organizationId" },
  { method: "POST", path: "/organization/accept-invitation", field: "invitationId" },
  { method: "POST", path: "/organization/reject-invitation", field: "invitationId" },
  { method: "POST", path: "/organization/cancel-invitation", field: "invitationId" },
  { method: "POST", path: "/organization/remove-member", field: "memberIdOrEmail" },
  { method: "POST", path: "/organization/update-member-role", field: "memberId", rest: { role: "member" } },
  { method: "POST", path: "/organization/update", field: "organizationId", rest: { data: {} } },
  { method: "GET", path: "/organization/get-invitation", field: "id" },
  { method: "GET", path: "/organization/get-full-organization", field: "organizationId" },
  { method: "GET", path: "/organization/list-invitations", field: "organizationId" },
  { method: "GET", path: "/organization/list-members", field: "organizationId" },
  { method: "POST", path: "/revoke-session", field: "token" },
  // Public: what a signed-out invitee sees before signing in.
  { method: "GET", path: "/invitation-preview", field: "id" },
];

const UUID = "0f0e0d0c-0b0a-4908-8706-050403020100";
// Never a valid id: each is malformed as a UUID, an email or a session token.
const FIXED: unknown[] = [
  "", " ", "not-a-uuid", UUID.slice(0, -1), `${UUID}0`, `{${UUID}}`, `${UUID} `, UUID.replaceAll("-", "_"),
  "'; select 1; --", "%00", "\u0000", "é漢🙂", "x".repeat(10_000), 0, -1, 1e308, true, {}, [], ["x"],
];
// Code points, not UTF-16 units, so the emoji is never split into a lone surrogate.
const ALPHABET = Array.from("abcdef0123456789-_ .@%'\"\\/{}é漢🙂\u0000\n");

// mulberry32: a fixed seed keeps a failure reproducible run to run.
function prng(seed: number): () => number {
  let a = seed;
  return () => {
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

function randomValues(count: number, seed: number): string[] {
  const next = prng(seed);
  return Array.from({ length: count }, () => {
    const length = 1 + Math.floor(next() * 48);
    return Array.from({ length }, () => ALPHABET[Math.floor(next() * ALPHABET.length)]).join("");
  });
}

test("organization and session endpoints answer malformed ids with a 4xx, never a 5xx", async () => {
  test.setTimeout(180_000);
  const context = await request.newContext({ baseURL: env.webUrl, storageState: statePath("admin") });
  const failures: string[] = [];
  try {
    for (const [index, endpoint] of ENDPOINTS.entries()) {
      for (const value of [...FIXED, ...randomValues(20, index + 1)]) {
        const url = `/api/auth${endpoint.path}`;
        const res =
          endpoint.method === "GET"
            ? await context.get(url, { params: { [endpoint.field]: typeof value === "string" ? value : JSON.stringify(value) } })
            : await context.post(url, { headers: { origin: env.webUrl }, data: { ...endpoint.rest, [endpoint.field]: value } });
        if (res.status() >= 500) failures.push(`${endpoint.method} ${endpoint.path} ${endpoint.field}=${JSON.stringify(value).slice(0, 60)} -> ${res.status()}`);
      }
    }
  } finally {
    await context.dispose();
  }
  expect(failures).toEqual([]);
});
