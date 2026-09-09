import { env } from "./env";

// Minimal Clerk Backend API client for the development or staging instance. Used for the real invitation
// and user-lifecycle flows: create an organization invitation, read its accept URL, create and delete the
// throwaway users the suite makes. Refuses a live key.
const BASE = "https://api.clerk.com/v1";

function key(): string {
  if (!env.clerkSecretKey) throw new Error("e2e: E2E_CLERK_SECRET_KEY is required for onboarding flows");
  if (env.clerkSecretKey.startsWith("sk_live_")) throw new Error("e2e refused: Clerk secret key is a live key");
  return env.clerkSecretKey;
}

async function call<T>(method: string, path: string, body?: unknown): Promise<T> {
  const res = await fetch(`${BASE}${path}`, {
    method,
    headers: { authorization: `Bearer ${key()}`, "content-type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!res.ok) throw new Error(`clerk ${method} ${path} -> ${res.status}: ${await res.text()}`);
  return (await res.json()) as T;
}

export async function organizationIdByName(name: string): Promise<string> {
  const r = await call<{ data: Array<{ id: string; name: string }> }>("GET", `/organizations?query=${encodeURIComponent(name)}&limit=10`);
  const org = r.data.find((o) => o.name === name);
  if (!org) throw new Error(`clerk: organization ${name} not found`);
  return org.id;
}

// Creates an organization invitation and returns the URL the invitee opens. redirect_url points at the app so
// the accept flow lands in the real sign-up screen.
export async function inviteToOrganization(orgId: string, email: string, role: "org:admin" | "org:member", inviterUserId: string): Promise<{ id: string; url: string }> {
  const inv = await call<{ id: string; url?: string }>("POST", `/organizations/${orgId}/invitations`, { email_address: email, role, inviter_user_id: inviterUserId, redirect_url: `${env.webUrl}/accept-invitation` });
  if (!inv.url) throw new Error("clerk: invitation has no url; enable invitation URLs on the instance");
  return { id: inv.id, url: inv.url };
}

export async function userIdByEmail(email: string): Promise<string> {
  const r = await call<Array<{ id: string }>>("GET", `/users?email_address=${encodeURIComponent(email)}&limit=1`);
  const u = r[0];
  if (!u) throw new Error(`clerk: user ${email} not found`);
  return u.id;
}

export async function setOrganizationRole(orgId: string, userId: string, role: "org:admin" | "org:member"): Promise<void> {
  await call("PATCH", `/organizations/${orgId}/memberships/${userId}`, { role });
}

export async function removeFromOrganization(orgId: string, userId: string): Promise<void> {
  await call("DELETE", `/organizations/${orgId}/memberships/${userId}`);
}

export async function deleteUser(userId: string): Promise<void> {
  await call("DELETE", `/users/${userId}`);
}

// Clerk development instances accept +clerk_test addresses with the fixed verification code 424242.
// This is Clerk's sanctioned way to run the real sign-up flow without an inbox; it does not exist on production instances.
export function testEmail(prefix: string): string {
  return `${prefix}+clerk_test@harborfresh.test`;
}
export const TEST_OTP = "424242";
