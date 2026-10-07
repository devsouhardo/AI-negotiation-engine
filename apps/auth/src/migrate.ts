import { getMigrations } from "better-auth/db/migration"

import { auth, pool } from "./auth.js"

// Creates schema auth and every table Better Auth and its plugins need. Idempotent; runs before the server
// starts (see package.json start) and by hand with `pnpm migrate`.
export async function migrate(): Promise<void> {
  await pool.query("create schema if not exists auth")
  const { runMigrations } = await getMigrations(auth.options)
  await runMigrations()

  // The API reads auth.member per request to end a removed or demoted member's access (#660); grant read only.
  await pool.query(`
    DO $$
    BEGIN
      IF EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'apron_app') THEN
        GRANT USAGE ON SCHEMA auth TO apron_app;
        GRANT SELECT ON auth.member TO apron_app;
      END IF;
    END
    $$;
  `)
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
