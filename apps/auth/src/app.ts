import { Hono } from "hono"

import { lastMail, trackMail, type MailKind } from "./email.js"

type Deps = {
  handler: (req: Request) => Promise<Response>
  ping: () => Promise<void>
  deleteUser: (email: string) => Promise<void>
  isProduction: boolean
}

const KINDS: MailKind[] = ["verification", "reset", "invitation"]

// The HTTP surface, separated from the Better Auth instance so it can be built in tests without a database.
export function createApp({ handler, ping, deleteUser, isProduction }: Deps) {
  const app = new Hono()

  app.get("/healthz", async (c) => {
    await ping()
    return c.json({ status: "ok" })
  })

  if (!isProduction) {
    // Test-only routes: the link the service would have emailed, and cleanup of throwaway users.
    app.get("/api/auth/testing/outbox", (c) => {
      const email = c.req.query("email") ?? ""
      const kind = c.req.query("kind") as MailKind
      if (!email || !KINDS.includes(kind)) return c.json({ error: "email and kind=verification|reset|invitation required" }, 400)
      const mail = lastMail(email, kind)
      return mail ? c.json({ url: mail.url }) : c.json({ error: "no mail" }, 404)
    })
    app.delete("/api/auth/testing/users/:email", async (c) => {
      await deleteUser(decodeURIComponent(c.req.param("email")))
      return c.body(null, 204)
    })
  }

  app.all("/api/auth/*", async (c) => {
    const { result, failed } = await trackMail(() => handler(c.req.raw))
    // Reset stays generic on purpose: it answers the same for known and unknown addresses, and a 502 only for
    // known ones would reveal which addresses have accounts while mail is down.
    if (!failed || failed === "reset") return result
    // Whatever the route wrote stays written (the user, the pending invitation); the caller retries the send:
    // /verify resends verification, invite-member takes `resend: true`.
    return c.json({ code: "EMAIL_SEND_FAILED", message: `The ${failed} email could not be sent. Try again later.` }, 502)
  })
  return app
}
