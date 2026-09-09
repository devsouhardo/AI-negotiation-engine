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

const resend = env.resendApiKey ? new Resend(env.resendApiKey) : null
if (!resend && env.isProduction) {
  console.warn("RESEND_API_KEY is empty: verification, reset and invitation mails will fail until it is set")
}

export async function sendMail(mail: Mail): Promise<void> {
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
