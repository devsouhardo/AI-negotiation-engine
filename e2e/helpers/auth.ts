import { env } from "./env";

// Talks to the self-hosted Better Auth service (apps/auth) the way the app does: the organization plugin's
// HTTP API as the signed-in admin, plus the local-only /testing/outbox that returns the links the service would
// have emailed (verification, reset, invitation). Nothing here exists on production: the outbox route is mounted
// only when ENV is local or staging, which is one of the reasons the suite refuses production.
const BASE = `${env.webUrl}/api/auth`;

async function call<T>(method: string, path: string, cookie: string, body?: unknown): Promise<T> {
  const res = await fetch(`${BASE}${path}`, {
    method,
    headers: { cookie, "content-type": "application/json", origin: env.webUrl },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!res.ok) throw new Error(`auth ${method} ${path} -> ${res.status}: ${await res.text()}`);
  return (await res.json()) as T;
}

export type OrgRole = "admin" | "member";

export async function organizationIdByName(cookie: string, name: string): Promise<string> {
  const orgs = await call<Array<{ id: string; name: string }>>("GET", "/organization/list", cookie);
  const org = orgs.find((o) => o.name === name);
  if (!org) throw new Error(`auth: organization ${name} not found`);
  return org.id;
}

// The app sends invitations itself; the suite reads the pending invitation id back and builds the accept URL
// the invitation email would carry, because there is no inbox to open.
export async function invitationUrl(cookie: string, orgId: string, email: string): Promise<string> {
  const list = await call<Array<{ id: string; email: string; status: string }>>("GET", `/organization/list-invitations?organizationId=${orgId}`, cookie);
  const inv = list.find((i) => i.email === email && i.status === "pending");
  if (!inv) throw new Error(`auth: no pending invitation for ${email}`);
  return `${env.webUrl}/accept-invitation?id=${inv.id}`;
}

export async function memberIdByEmail(cookie: string, orgId: string, email: string): Promise<string> {
  const r = await call<{ members: Array<{ id: string; user: { email: string } }> }>("GET", `/organization/get-full-organization?organizationId=${orgId}`, cookie);
  const m = r.members.find((x) => x.user.email === email);
  if (!m) throw new Error(`auth: ${email} is not a member of ${orgId}`);
  return m.id;
}

export async function setOrganizationRole(cookie: string, orgId: string, memberId: string, role: OrgRole): Promise<void> {
  await call("POST", "/organization/update-member-role", cookie, { organizationId: orgId, memberId, role });
}

export async function removeFromOrganization(cookie: string, orgId: string, memberId: string): Promise<void> {
  await call("POST", "/organization/remove-member", cookie, { organizationId: orgId, memberIdOrEmail: memberId });
}

// Deletes a throwaway user through the local-only testing route (issue 148).
export async function deleteUser(email: string): Promise<void> {
  const res = await fetch(`${BASE}/testing/users/${encodeURIComponent(email)}`, { method: "DELETE" });
  if (!res.ok && res.status !== 404) throw new Error(`auth: delete ${email} -> ${res.status}`);
}

// Last link the service would have emailed to this address (kind: verification | reset | invitation).
export async function outboxLink(email: string, kind: "verification" | "reset" | "invitation"): Promise<string> {
  const res = await fetch(`${BASE}/testing/outbox?email=${encodeURIComponent(email)}&kind=${kind}`);
  if (!res.ok) throw new Error(`auth: outbox ${email} ${kind} -> ${res.status}`);
  const { url } = (await res.json()) as { url: string };
  return url;
}

export function testEmail(prefix: string): string {
  return `${prefix}+e2e@harborfresh.test`;
}
