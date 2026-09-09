// All configuration comes from the environment (Doppler dev or stg config). Nothing is read from files.
function req(name: string, fallback?: string): string {
  const v = process.env[name] ?? fallback;
  if (v === undefined || v === "") throw new Error(`e2e: missing env ${name}. Run through doppler run or export it.`);
  return v;
}
function opt(name: string): string | undefined {
  const v = process.env[name];
  return v === "" ? undefined : v;
}

// Every account is a real user in the Clerk development or staging instance. Passwords live in Doppler.
// buyer, admin: members of the seeded tenant (Harbor Fresh Foods Ltd).
// otherAdmin: admin of a second tenant (Nordic Test Co) used to prove isolation through the UI and API.
// operator: a Harbor Fresh admin whose app_user has is_operator, may see cross-tenant job lists.
// noOrg: a user who belongs to no organization, must see the not-provisioned page and nothing else.
export type Role = "buyer" | "admin" | "otherAdmin" | "operator" | "noOrg";
export type Account = { email: string; password: string; org?: string };

const accounts: Record<Role, Account | undefined> = {
  buyer: { email: req("E2E_BUYER_EMAIL", "buyer@harborfresh.test"), password: req("E2E_BUYER_PASSWORD"), org: req("E2E_ORG_NAME", "Harbor Fresh Foods Ltd") },
  admin: { email: req("E2E_ADMIN_EMAIL", "admin@harborfresh.test"), password: req("E2E_ADMIN_PASSWORD"), org: req("E2E_ORG_NAME", "Harbor Fresh Foods Ltd") },
  otherAdmin: opt("E2E_OTHER_ADMIN_PASSWORD") ? { email: req("E2E_OTHER_ADMIN_EMAIL", "admin@nordictest.test"), password: req("E2E_OTHER_ADMIN_PASSWORD"), org: req("E2E_OTHER_ORG_NAME", "Nordic Test Co") } : undefined,
  operator: opt("E2E_OPERATOR_PASSWORD") ? { email: req("E2E_OPERATOR_EMAIL", "operator@harborfresh.test"), password: req("E2E_OPERATOR_PASSWORD"), org: req("E2E_ORG_NAME", "Harbor Fresh Foods Ltd") } : undefined,
  noOrg: opt("E2E_NOORG_PASSWORD") ? { email: req("E2E_NOORG_EMAIL", "noorg@harborfresh.test"), password: req("E2E_NOORG_PASSWORD") } : undefined,
};

export const env = {
  webUrl: req("E2E_WEB_URL", "http://localhost:5173"),
  apiUrl: req("E2E_API_URL", "http://localhost:8000"),
  accounts,
  orgName: req("E2E_ORG_NAME", "Harbor Fresh Foods Ltd"),
  otherOrgName: req("E2E_OTHER_ORG_NAME", "Nordic Test Co"),
  clerkPublishableKey: opt("E2E_CLERK_PUBLISHABLE_KEY") ?? "",
  // Clerk backend key of the development or staging instance, used only for invitations and cleanup of users the suite creates.
  clerkSecretKey: opt("E2E_CLERK_SECRET_KEY") ?? "",
  // Shared with the inbound email endpoint so specs can post supplier replies as the Cloudflare worker would.
  ingestHmacSecret: opt("E2E_INGEST_HMAC_SECRET") ?? "",
  ingestAddress: opt("E2E_INGEST_ADDRESS") ?? "",
};

export function account(role: Role): Account {
  const a = accounts[role];
  if (!a) throw new Error(`e2e: no credentials for role ${role}; set E2E_${role.toUpperCase()}_PASSWORD in Doppler`);
  return a;
}

export function hasRole(role: Role): boolean {
  return accounts[role] !== undefined;
}
