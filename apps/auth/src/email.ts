import { AsyncLocalStorage } from "node:async_hooks"

import { Resend } from "resend"

import { env } from "./env.js"

export type MailKind = "verification" | "reset" | "invitation"
export type Mail = { to: string; kind: MailKind; subject: string; url: string; text: string }

// Outside production every mail is also kept in memory so the e2e suite can read the link it would have
// received (GET /api/auth/testing/outbox). Newest first, bounded.
const outbox: Mail[] = []
const OUTBOX_LIMIT = 500

export function lastMail(to: string, kind: MailKind): Mail | undefined {
  return outbox.find((m) => m.to === to && m.kind === kind)
}

// Production always sends; elsewhere only with AUTH_SEND_MAIL=true, so a real key paired with a local sender
// (apron@localhost) does not fail every local sign-up. The outbox below covers local and CI.
const resend = env.resendApiKey && (env.isProduction || env.sendMail) ? new Resend(env.resendApiKey) : null
if (!resend && env.isProduction) {
  console.warn("RESEND_API_KEY is empty: verification, reset and invitation mails will fail until it is set")
}

// Better Auth awaits the mail callbacks but catches what they throw and only logs "Failed to run background
// task" (runInBackgroundOrAwait), so a route whose mail failed would still answer 200. sendMail records the
// failure in the scope of the request that sent it instead, and app.ts answers that request with a 502
// (except reset, see app.ts).
const failedMail = new AsyncLocalStorage<{ kind?: MailKind }>()

// Runs one request and reports the kind of mail that failed to send during it, if any.
export async function trackMail<T>(run: () => Promise<T>) {
  const scope: { kind?: MailKind } = {}
  const result = await failedMail.run(scope, run)
  return { result, failed: scope.kind }
}

export async function sendMail(mail: Mail): Promise<void> {
  try {
    await deliver(mail)
  } catch (e) {
    const scope = failedMail.getStore()
    if (scope) scope.kind = mail.kind
    throw e
  }
}

async function deliver(mail: Mail): Promise<void> {
  if (!env.isProduction) {
    outbox.unshift(mail)
    if (outbox.length > OUTBOX_LIMIT) outbox.length = OUTBOX_LIMIT
    console.log(`[mail:${mail.kind}] ${mail.to} ${mail.url}`)
  }
  if (!resend) {
    if (env.isProduction) throw new Error("email delivery is not configured (RESEND_API_KEY)")
    return
  }
  const { error } = await resend.emails.send({ from: env.from, to: mail.to, subject: mail.subject, text: mail.text })
  if (error) throw new Error(`resend: ${error.message}`)
}
