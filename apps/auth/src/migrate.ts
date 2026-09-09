import { getMigrations } from "better-auth/db/migration"

import { auth, pool } from "./auth.js"

// Creates schema auth and every table Better Auth and its plugins need. Idempotent; runs before the server
// starts (see package.json start) and by hand with `pnpm migrate`.
export async function migrate(): Promise<void> {
  await pool.query("create schema if not exists auth")
  const { runMigrations } = await getMigrations(auth.options)
  await runMigrations()
}

if (process.argv[1]?.endsWith("migrate.js") || process.argv[1]?.endsWith("migrate.ts")) {
  migrate()
    .then(() => {
      console.log("auth: migrations applied")
      return pool.end()
    })
    .catch((e: unknown) => {
      console.error(e)
      process.exit(1)
    })
}
