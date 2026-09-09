import { serve } from "@hono/node-server"

import { createApp } from "./app.js"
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

const app = createApp({
  handler: (req) => auth.handler(req),
  ping: async () => {
    await pool.query("select 1")
  },
  deleteUser,
  isProduction: env.isProduction,
})

serve({ fetch: app.fetch, port: env.port }, (info) => {
  console.log(`auth: ${env.ENV} listening on ${info.port}, issuer ${env.baseUrl}, audience ${env.appBaseUrl}`)
})
