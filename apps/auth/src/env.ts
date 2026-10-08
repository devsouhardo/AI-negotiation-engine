// Every setting comes from the environment (Doppler locally, the Doppler to Dokploy sync in production).
// BETTER_AUTH_SECRET and BETTER_AUTH_URL are read by Better Auth itself; they are checked here so a
// missing one fails at boot with its name instead of somewhere inside a request.
function req(name: string): string {
  const v = process.env[name]
  if (!v) throw new Error(`Missing required setting: ${name}`)
  return v
}

export type Env = "local" | "staging" | "production"

const ENV = req("ENV") as Env
if (!["local", "staging", "production"].includes(ENV)) throw new Error(`ENV must be local, staging or production, got ${ENV}`)

export const env = {
  ENV,
  isProduction: ENV === "production",
  port: Number(process.env.PORT ?? 3001),
  secret: req("BETTER_AUTH_SECRET"),
  baseUrl: req("BETTER_AUTH_URL"),
  webBaseUrl: req("WEB_BASE_URL"),
  appBaseUrl: req("APP_BASE_URL"),
  databaseUrl: req("AUTH_DATABASE_URL"),
  jwtTtlSeconds: Number(process.env.AUTH_JWT_TTL ?? 900),
  resendApiKey: process.env.RESEND_API_KEY ?? "",
  // Outside production mail goes only to the outbox unless this is "true"; production always sends.
  sendMail: process.env.AUTH_SEND_MAIL === "true",
  from: process.env.AUTH_FROM ?? "APRON <apron@localhost>",
}
