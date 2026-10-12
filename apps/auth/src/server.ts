import { serve } from "@hono/node-server"

import { createApp, type InvitationPreview } from "./app.js"
import { auth, pool } from "./auth.js"
import { env } from "./env.js"

// Removes a user and everything hanging off it. Local and staging only (see app.ts).
async function deleteUser(email: string): Promise<void> {
  await pool.query(
    `with u as (select id from "user" where email = $1)
     , s as (delete from session where "userId" in (select id from u))
     , a as (delete from account where "userId" in (select id from u))
     , m as (delete from member where "userId" in (select id from u))
     , i as (delete from invitation where email = $1)
     delete from "user" where id in (select id from u)`,
    [email],
  )
}

// The public invitation preview: only a pending invitation that has not expired answers.
async function invitationPreview(id: string): Promise<InvitationPreview | null> {
  const r = await pool.query<InvitationPreview>(
    `select o.name as "organizationName", u.email as "inviterEmail", i.role
       from invitation i
       join organization o on o.id = i."organizationId"
       join "user" u on u.id = i."inviterId"
      where i.id = $1 and i.status = 'pending' and i."expiresAt" > now()`,
    [id],
  )
  return r.rows[0] ?? null
}

const app = createApp({
  handler: (req) => auth.handler(req),
  ping: async () => {
    await pool.query("select 1")
  },
  deleteUser,
  invitationPreview,
  isProduction: env.isProduction,
})

serve({ fetch: app.fetch, port: env.port }, (info) => {
  console.log(`auth: ${env.ENV} listening on ${info.port}, issuer ${env.baseUrl}, audience ${env.appBaseUrl}`)
})
