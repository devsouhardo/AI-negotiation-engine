import { Hono } from "hono"

import { lastMail, trackMail, type MailKind } from "./email.js"
import { hasNul, invalidIdField, isUuid } from "./ids.js"

// What a signed-out invitee may see before signing in: who invited them, to what, as which role.
export type InvitationPreview = { organizationName: string; inviterEmail: string; role: string }

type Deps = {
  handler: (req: Request) => Promise<Response>
  ping: () => Promise<void>
  deleteUser: (email: string) => Promise<void>
  // A pending, unexpired invitation by id, or null for anything else.
  invitationPreview: (id: string) => Promise<InvitationPreview | null>
  isProduction: boolean
}

const KINDS: MailKind[] = ["verification", "reset", "invitation"]

async function jsonBody(req: Request): Promise<Record<string, unknown>> {
  if (req.method === "GET" || req.method === "HEAD") return {}
  const contentType = (req.headers.get("content-type") ?? "").toLowerCase()
  if (!contentType.includes("application/json")) return {}
  try {
    const body: unknown = await req.clone().json()
    if (typeof body === "object" && body !== null && !Array.isArray(body)) {
      return body as Record<string, unknown>
    }
    return {}
  } catch {
    return {}
  }
}

// The HTTP surface, separated from the Better Auth instance so it can be built in tests without a database.
export function createApp({ handler, ping, deleteUser, invitationPreview, isProduction }: Deps) {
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

  app.use("/api/auth/*", async (c, next) => {
    if (hasNul(c.req.queries()) || hasNul(await jsonBody(c.req.raw))) {
      return c.json({ code: "INVALID_INPUT", message: "Text fields cannot contain NUL characters." }, 400)
    }
    await next()
  })

  // A non-UUID id would reach Postgres as a uuid cast and come back as a 500 (#656).
  app.use("/api/auth/organization/*", async (c, next) => {
    const field = invalidIdField(c.req.path, { ...c.req.query(), ...(await jsonBody(c.req.raw)) })
    if (field) return c.json({ code: "INVALID_ID", message: `${field} is not a valid id.` }, 400)
    await next()
  })

  // Better Auth's get-invitation needs the invitee's session, so the sign-in and accept pages could not say which
  // organization a signed-out visitor is joining. The id is an unguessable UUID from the invitation email.
  app.get("/api/auth/invitation-preview", async (c) => {
    const id = c.req.query("id") ?? ""
    if (!isUuid(id)) return c.json({ code: "INVALID_ID", message: "id is not a valid id." }, 400)
    const preview = await invitationPreview(id)
    if (!preview) return c.json({ code: "INVITATION_NOT_FOUND", message: "This invitation is no longer valid." }, 404)
    return c.json(preview)
  })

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
