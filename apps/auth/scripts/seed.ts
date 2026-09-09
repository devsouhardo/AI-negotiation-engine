import { auth, pool } from "../src/auth.js"
import { migrate } from "../src/migrate.js"

// The e2e accounts from e2e/README.md. Idempotent: existing users and organizations are reused.
// Passwords come from the E2E_*_PASSWORD names in Doppler (dev, stg). Never run against production.
type Seed = { email: string; name: string; password: string; org?: string; role?: "admin" | "member"; operator?: boolean }

const pw = (name: string) => {
  const v = process.env[name]
  if (!v) throw new Error(`seed: missing ${name}`)
  return v
}

const orgs = { harbor: { name: "Harbor Fresh Foods Ltd", slug: "harbor-fresh" }, nordic: { name: "Nordic Test Co", slug: "nordic-test" } }

const users: Seed[] = [
  { email: "admin@harborfresh.test", name: "Harbor Admin", password: pw("E2E_ADMIN_PASSWORD"), org: "harbor", role: "admin" },
  { email: "buyer@harborfresh.test", name: "Harbor Buyer", password: pw("E2E_BUYER_PASSWORD"), org: "harbor", role: "member" },
  { email: "operator@harborfresh.test", name: "Platform Operator", password: pw("E2E_OPERATOR_PASSWORD"), org: "harbor", role: "admin", operator: true },
  { email: "admin@nordictest.test", name: "Nordic Admin", password: pw("E2E_OTHER_ADMIN_PASSWORD"), org: "nordic", role: "admin" },
  { email: "noorg@harborfresh.test", name: "No Org", password: pw("E2E_NOORG_PASSWORD") },
]

async function ensureUser(u: Seed): Promise<string> {
  const existing = await pool.query<{ id: string }>('select id from "user" where email = $1', [u.email])
  if (existing.rows[0]) return existing.rows[0].id
  const r = await auth.api.signUpEmail({ body: { email: u.email, password: u.password, name: u.name } })
  // Seeded accounts skip the verification mail; they are ours.
  await pool.query('update "user" set "emailVerified" = true, is_operator = $2 where id = $1', [r.user.id, u.operator === true])
  return r.user.id
}

async function ensureOrg(ownerId: string, org: { name: string; slug: string }): Promise<string> {
  const existing = await pool.query<{ id: string }>("select id from organization where slug = $1", [org.slug])
  if (existing.rows[0]) return existing.rows[0].id
  const r = await auth.api.createOrganization({ body: { name: org.name, slug: org.slug, userId: ownerId } })
  if (!r) throw new Error(`seed: could not create ${org.slug}`)
  return r.id
}

async function ensureMember(userId: string, organizationId: string, role: "admin" | "member"): Promise<void> {
  const existing = await pool.query('select 1 from member where "userId" = $1 and "organizationId" = $2', [userId, organizationId])
  if (existing.rowCount) return
  await auth.api.addMember({ body: { userId, organizationId, role } })
}

async function main() {
  if (process.env.ENV === "production") throw new Error("seed: refusing to run against production")
  await migrate()
  const ids = new Map<string, string>()
  for (const u of users) ids.set(u.email, await ensureUser(u))
  const harbor = await ensureOrg(ids.get("admin@harborfresh.test")!, orgs.harbor)
  const nordic = await ensureOrg(ids.get("admin@nordictest.test")!, orgs.nordic)
  for (const u of users) {
    if (!u.org || !u.role) continue
    await ensureMember(ids.get(u.email)!, u.org === "harbor" ? harbor : nordic, u.role)
  }
  console.log(`seed: ${users.length} users, 2 organizations`)
}

main()
  .then(() => pool.end())
  .catch((e: unknown) => {
    console.error(e)
    process.exit(1)
  })
