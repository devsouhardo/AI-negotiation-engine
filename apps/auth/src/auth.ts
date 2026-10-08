import { betterAuth } from "better-auth"
import { APIError, createAuthMiddleware } from "better-auth/api"
import { jwt } from "better-auth/plugins/jwt"
import { organization } from "better-auth/plugins/organization"
import { Pool, TypeOverrides } from "pg"

import { pgAuditWriter, teamAudit } from "./audit.js"
import { offboardHooks } from "./offboard.js"
import { buildClaims } from "./claims.js"
import { sendMail } from "./email.js"
import { env } from "./env.js"

// node-postgres returns int8 as a string. Better Auth stores rateLimit.lastRequest as bigint milliseconds and
// adds the window to it, so a string concatenates into a retry time of trillions of seconds (#669).
// Millisecond timestamps fit a JS number exactly.
export const pgTypes = new TypeOverrides()
pgTypes.setTypeParser(20, Number)

// One pool for Better Auth and for the two lookups the token needs. Every connection works in schema auth
// through a startup parameter, so it is in place before the first query. This means the service must talk to
// Postgres directly (pgbouncer rejects startup options); the compose stack and the dev URL both do.
export const pool = new Pool({ connectionString: env.databaseUrl, options: "-c search_path=auth", types: pgTypes })

type Membership = { organizationId: string; role: string }

async function membership(userId: string, organizationId: string | null | undefined): Promise<Membership | null> {
  if (!organizationId) return null
  const r = await pool.query<Membership>(
    'select "organizationId", role from member where "userId" = $1 and "organizationId" = $2',
    [userId, organizationId],
  )
  return r.rows[0] ?? null
}

async function firstOrganization(userId: string): Promise<string | null> {
  const r = await pool.query<{ organizationId: string }>(
    'select "organizationId" from member where "userId" = $1 order by "createdAt" limit 1',
    [userId],
  )
  return r.rows[0]?.organizationId ?? null
}

// Every team change is audited here: the API never sees invites or removals, only the mirrored role on the next
// request, so this service is the one place that sees the change and the real actor's session (golden rule 10).
const audit = teamAudit(pgAuditWriter((sql, params) => pool.query(sql, params)))

export const NAME_MAX = 100

// A blank name leaves the user menu and every "who did this" label empty (#657). Trimmed, 1 to 100 characters,
// checked before the route so a duplicate email and a new one answer the same.
export const requireName = createAuthMiddleware(async (ctx) => {
  if (ctx.path !== "/sign-up/email" && ctx.path !== "/update-user") return
  const raw: unknown = (ctx.body as { name?: unknown } | undefined)?.name
  if (raw === undefined && ctx.path === "/update-user") return
  const name = typeof raw === "string" ? raw.trim() : ""
  if (name.length < 1 || name.length > NAME_MAX) {
    throw new APIError("BAD_REQUEST", { code: "INVALID_NAME", message: `Enter a name of 1 to ${NAME_MAX} characters.` })
  }
  return { context: { body: { ...(ctx.body as object), name } } }
})

export const auth = betterAuth({
  appName: "APRON",
  database: pool,
  trustedOrigins: [env.webBaseUrl],
  user: {
    additionalFields: {
      // Set by operators through SQL or the seed script, never by the user (input: false).
      is_operator: { type: "boolean", required: false, defaultValue: false, input: false },
    },
  },
  emailAndPassword: {
    enabled: true,
    requireEmailVerification: true,
    // apps/web/src/lib/auth.ts MIN_PASSWORD_LENGTH states this to users; change both together.
    minPasswordLength: 8,
    maxPasswordLength: 128,
    // A reset answers a stolen password, so it must sign the thief out too (#662).
    revokeSessionsOnPasswordReset: true,
    sendResetPassword: async ({ user, url }) => {
      await sendMail({ to: user.email, kind: "reset", url, subject: "Reset your APRON password", text: `Reset your password: ${url}` })
    },
  },
  emailVerification: {
    sendOnSignUp: true,
    autoSignInAfterVerification: true,
    sendVerificationEmail: async ({ user, url }) => {
      await sendMail({ to: user.email, kind: "verification", url, subject: "Verify your APRON email", text: `Verify your email: ${url}` })
    },
  },
  session: {
    expiresIn: 60 * 60 * 24 * 7,
    cookieCache: { enabled: true, maxAge: 5 * 60 },
  },
  databaseHooks: {
    session: {
      create: {
        // A fresh session starts in the user's first organization, so the first token already carries org_id.
        before: async (session) => ({ data: { ...session, activeOrganizationId: await firstOrganization(session.userId) } }),
      },
    },
  },
  hooks: {
    before: requireName,
    after: audit.hooks.after,
  },
  advanced: {
    database: { generateId: "uuid" },
    useSecureCookies: env.isProduction,
    // Behind Traefik the socket address is the proxy, so per-IP rate limiting needs the forwarded header.
    ipAddress: { ipAddressHeaders: ["x-forwarded-for"] },
  },
  // Better Auth's database limiter resets a key only after `window` seconds with no request, so its
  // default (100 per 10 s) caps a whole burst of use per IP: an office behind one address, or one busy
  // session reloading screens, gets 429s on these per-page reads and the app loses its session state.
  // They only answer for a valid session cookie. Sign-in, sign-up and password routes keep their limits.
  rateLimit: {
    enabled: true,
    storage: "database",
    customRules: {
      "/get-session": false,
      "/token": false,
      "/organization/get-full-organization": false,
      "/organization/list": false,
      "/organization/get-active-member-role": false,
    },
  },
  plugins: [
    organization({
      invitationExpiresIn: 60 * 60 * 24 * 7,
      organizationHooks: { ...audit.organizationHooks, ...offboardHooks() },
      sendInvitationEmail: async (data) => {
        const url = `${env.webBaseUrl}/accept-invitation?id=${data.id}`
        await sendMail({
          to: data.email,
          kind: "invitation",
          url,
          subject: `Join ${data.organization.name} on APRON`,
          text: `${data.inviter.user.name} invited you to ${data.organization.name}: ${url}`,
        })
      },
    }),
    jwt({
      jwks: { keyPairConfig: { alg: "EdDSA", crv: "Ed25519" } },
      jwt: {
        issuer: env.baseUrl,
        audience: env.appBaseUrl,
        expirationTime: `${env.jwtTtlSeconds}s`,
        definePayload: async ({ user, session }) =>
          buildClaims(user, await membership(user.id, (session as { activeOrganizationId?: string | null }).activeOrganizationId)),
      },
    }),
  ],
})
