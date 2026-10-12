import { betterAuth } from "better-auth"
import { memoryAdapter } from "better-auth/adapters/memory"
import { organization } from "better-auth/plugins/organization"
import { describe, expect, it, vi } from "vitest"

// Resend is replaced so a test can make one send fail the way a rejected request does.
const send = vi.hoisted(() => vi.fn(async (): Promise<{ error: { message: string } | null }> => ({ error: null })))
vi.mock("resend", () => ({ Resend: class { emails = { send } } }))

process.env.ENV ??= "local"
process.env.BETTER_AUTH_SECRET ??= "test-secret-test-secret-test-secret"
process.env.BETTER_AUTH_URL ??= "http://localhost:5173"
process.env.WEB_BASE_URL ??= "http://localhost:5173"
process.env.APP_BASE_URL ??= "http://localhost:8000"
process.env.AUTH_DATABASE_URL ??= "postgresql://x@localhost/x"
process.env.RESEND_API_KEY = "re_test"
// Opt in to sending outside production so the 502 path below goes through the (mocked) Resend client.
process.env.AUTH_SEND_MAIL = "true"

const { createApp } = await import("./app.js")
const { sendMail } = await import("./email.js")
const { auth: appAuth } = await import("./auth.js")

const deps = {
  handler: async () => new Response("auth", { status: 200 }),
  ping: async () => {},
  deleteUser: async () => {},
  invitationPreview: async () => null,
}

describe("app", () => {
  it("testing routes are absent when ENV is production", async () => {
    const app = createApp({ ...deps, isProduction: true })
    const res = await app.request("/api/auth/testing/outbox?email=a@b.test&kind=verification")
    // falls through to the Better Auth handler, never to the outbox
    expect(await res.text()).toBe("auth")
    expect((await app.request("/api/auth/testing/users/a%40b.test", { method: "DELETE" })).status).toBe(200)
  })

  it("outbox returns the last link of a kind for an address outside production", async () => {
    const app = createApp({ ...deps, isProduction: false })
    await sendMail({ to: "a@b.test", kind: "verification", url: "http://x/1", subject: "s", text: "t" })
    await sendMail({ to: "a@b.test", kind: "verification", url: "http://x/2", subject: "s", text: "t" })
    const res = await app.request("/api/auth/testing/outbox?email=a@b.test&kind=verification")
    expect(await res.json()).toEqual({ url: "http://x/2" })
    expect((await app.request("/api/auth/testing/outbox?email=a@b.test&kind=reset")).status).toBe(404)
    expect((await app.request("/api/auth/testing/outbox?email=a@b.test")).status).toBe(400)
  })

  it("sign-up and invite-member answer 502 when the mail send fails; reset keeps its generic 200", async () => {
    // A real Better Auth on the memory adapter, so the test pins how the library treats a throwing mail callback.
    const auth = betterAuth({
      database: memoryAdapter({ user: [], session: [], account: [], verification: [], organization: [], member: [], invitation: [] }),
      advanced: { database: { generateId: "uuid" } },
      emailAndPassword: {
        enabled: true,
        sendResetPassword: ({ user, url }) => sendMail({ to: user.email, kind: "reset", url, subject: "s", text: "t" }),
      },
      emailVerification: {
        sendOnSignUp: true,
        sendVerificationEmail: ({ user, url }) => sendMail({ to: user.email, kind: "verification", url, subject: "s", text: "t" }),
      },
      plugins: [
        organization({ sendInvitationEmail: (d) => sendMail({ to: d.email, kind: "invitation", url: d.id, subject: "s", text: "t" }) }),
      ],
    })
    const app = createApp({ ...deps, handler: auth.handler, isProduction: true })
    const post = (path: string, body: object, cookie = "") =>
      app.request(`/api/auth${path}`, { method: "POST", headers: { "content-type": "application/json", cookie }, body: JSON.stringify(body) })
    const rejected = { error: { message: "rejected" } }

    send.mockResolvedValueOnce(rejected)
    const signUp = await post("/sign-up/email", { email: "new@b.test", password: "password1234", name: "New" })
    expect(signUp.status).toBe(502)
    expect(await signUp.json()).toMatchObject({ code: "EMAIL_SEND_FAILED" })

    const owner = await post("/sign-up/email", { email: "owner@b.test", password: "password1234", name: "Owner" })
    const cookie = owner.headers.getSetCookie().map((c) => c.split(";")[0]).join("; ")
    const org = (await (await post("/organization/create", { name: "Org", slug: "org" }, cookie)).json()) as { id: string }

    send.mockResolvedValueOnce(rejected)
    const invite = await post("/organization/invite-member", { email: "buyer@b.test", role: "member", organizationId: org.id }, cookie)
    expect(invite.status).toBe(502)
    expect(await invite.json()).toMatchObject({ code: "EMAIL_SEND_FAILED" })

    // Reset answers the same for known and unknown addresses, so a failed send must not tell them apart.
    send.mockResolvedValueOnce(rejected)
    const reset = await post("/request-password-reset", { email: "owner@b.test", redirectTo: "/reset-password" })
    expect(send).toHaveBeenLastCalledWith(expect.objectContaining({ to: "owner@b.test" }))
    expect(reset.status).toBe(200)
  })

  it("healthz pings the database", async () => {
    let pinged = false
    const app = createApp({ ...deps, ping: async () => { pinged = true }, isProduction: true })
    expect((await app.request("/healthz")).status).toBe(200)
    expect(pinged).toBe(true)
  })

  it("accept-invitation, get-invitation and set-active with a non-UUID id return 400, never 500", async () => {
    const handler = vi.fn(async () => new Response("", { status: 500 }))
    const app = createApp({ ...deps, handler, isProduction: true })

    const acceptRes = await app.request("/api/auth/organization/accept-invitation", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ invitationId: "accept-invitation" }),
    })
    expect(acceptRes.status).toBe(400)
    const acceptBody = (await acceptRes.json()) as { code: string; message: string }
    expect(acceptBody).toMatchObject({ code: "INVALID_ID" })
    expect(acceptBody.message).toContain("invitationId")

    const getRes = await app.request("/api/auth/organization/get-invitation?id=accept-invitation")
    expect(getRes.status).toBe(400)
    expect(await getRes.json()).toMatchObject({ code: "INVALID_ID" })

    const setActiveRes = await app.request("/api/auth/organization/set-active", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ organizationId: "not-a-uuid" }),
    })
    expect(setActiveRes.status).toBe(400)
    expect(await setActiveRes.json()).toMatchObject({ code: "INVALID_ID" })

    const mixedCaseRes = await app.request("/api/auth/organization/accept-invitation", {
      method: "POST",
      headers: { "content-type": "Application/JSON" },
      body: JSON.stringify({ invitationId: "accept-invitation" }),
    })
    expect(mixedCaseRes.status).toBe(400)
    expect(await mixedCaseRes.json()).toMatchObject({ code: "INVALID_ID" })

    const upperCharsetRes = await app.request("/api/auth/organization/set-active", {
      method: "POST",
      headers: { "content-type": "APPLICATION/JSON; charset=utf-8" },
      body: JSON.stringify({ organizationId: "not-a-uuid" }),
    })
    expect(upperCharsetRes.status).toBe(400)
    expect(await upperCharsetRes.json()).toMatchObject({ code: "INVALID_ID" })

    expect(handler).not.toHaveBeenCalled()
  })

  it("a NUL character anywhere in a query or JSON body is a 400, never a Postgres 500 (#675)", async () => {
    const handler = vi.fn(async () => new Response("", { status: 500 }))
    const app = createApp({ ...deps, handler, isProduction: true })

    const revoke = await app.request("/api/auth/revoke-session", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ token: "abc\u0000def" }),
    })
    expect(revoke.status).toBe(400)
    expect(await revoke.json()).toMatchObject({ code: "INVALID_INPUT" })

    const nested = await app.request("/api/auth/organization/remove-member", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ memberIdOrEmail: "a\u0000@b.test", extra: { list: ["x\u0000"] } }),
    })
    expect(nested.status).toBe(400)

    const query = await app.request("/api/auth/organization/list-members?organizationId=%00")
    expect(query.status).toBe(400)
    expect(handler).not.toHaveBeenCalled()
  })

  it("valid, null and absent ids still reach Better Auth, with the body intact", async () => {
    const handler = vi.fn(async (req: Request) => new Response(await req.text(), { status: 200 }))
    const app = createApp({ ...deps, handler, isProduction: true })

    const validId = crypto.randomUUID()
    const acceptPayload = JSON.stringify({ invitationId: validId })
    const acceptRes = await app.request("/api/auth/organization/accept-invitation", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: acceptPayload,
    })
    expect(acceptRes.status).toBe(200)
    expect(await acceptRes.text()).toBe(acceptPayload)

    const nullOrgRes = await app.request("/api/auth/organization/set-active", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ organizationId: null }),
    })
    expect(nullOrgRes.status).toBe(200)

    const removeRes = await app.request("/api/auth/organization/remove-member", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ memberIdOrEmail: "a@b.test" }),
    })
    expect(removeRes.status).toBe(200)

    const listRes = await app.request("/api/auth/organization/list")
    expect(listRes.status).toBe(200)

    const signInRes = await app.request("/api/auth/sign-in/email", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ userId: "x" }),
    })
    expect(signInRes.status).toBe(200)
  })
})

describe("invitation preview", () => {
  const preview = { organizationName: "Harbor Fresh Foods", inviterEmail: "admin@harborfresh.test", role: "member" }

  it("answers a pending invitation's organization, inviter and role without a session", async () => {
    const id = crypto.randomUUID()
    const invitationPreview = vi.fn(async () => preview)
    const handler = vi.fn(async () => new Response("auth", { status: 200 }))
    const app = createApp({ ...deps, handler, invitationPreview, isProduction: true })

    const res = await app.request(`/api/auth/invitation-preview?id=${id}`)
    expect(res.status).toBe(200)
    expect(await res.json()).toEqual(preview)
    expect(invitationPreview).toHaveBeenCalledWith(id)
    expect(handler).not.toHaveBeenCalled()
  })

  it("is a 404 for an invitation that is unknown, expired, accepted or cancelled", async () => {
    const app = createApp({ ...deps, invitationPreview: async () => null, isProduction: true })

    const res = await app.request(`/api/auth/invitation-preview?id=${crypto.randomUUID()}`)
    expect(res.status).toBe(404)
    expect(await res.json()).toMatchObject({ code: "INVITATION_NOT_FOUND" })
  })

  it.each(["", "not-a-uuid", "%00", "0f0e0d0c-0b0a-4908-8706-05040302010"])(
    "rejects a missing or malformed id (%j) with a 400 before any query",
    async (id) => {
      const invitationPreview = vi.fn(async () => preview)
      const app = createApp({ ...deps, invitationPreview, isProduction: true })

      const res = await app.request(`/api/auth/invitation-preview?id=${id}`)
      expect(res.status).toBe(400)
      expect(invitationPreview).not.toHaveBeenCalled()
    },
  )
})

describe("password reset", () => {
  it("signs out every earlier session (#662)", async () => {
    let resetToken = ""
    // The library on the memory adapter, with the app's own reset policy.
    const auth = betterAuth({
      database: memoryAdapter({ user: [], session: [], account: [], verification: [] }),
      emailAndPassword: {
        enabled: true,
        revokeSessionsOnPasswordReset: appAuth.options.emailAndPassword?.revokeSessionsOnPasswordReset,
        sendResetPassword: async ({ token }) => {
          resetToken = token
        },
      },
    })
    const signUp = await auth.api.signUpEmail({
      body: { email: "reset@b.test", password: "old-password-1", name: "Reset" },
      asResponse: true,
    })
    const cookie = signUp.headers.get("set-cookie") ?? ""
    const before = await auth.api.getSession({ headers: new Headers({ cookie }) })
    expect(before?.user.email).toBe("reset@b.test")

    await auth.api.requestPasswordReset({ body: { email: "reset@b.test", redirectTo: "/reset" } })
    await auth.api.resetPassword({ body: { newPassword: "new-password-1", token: resetToken } })

    expect(await auth.api.getSession({ headers: new Headers({ cookie }) })).toBeNull()
  })
})

describe("name validation", () => {
  it("sign-up with a blank or oversized name is rejected (#657)", async () => {
    const db: { user: Array<{ name: string }>; session: unknown[]; account: unknown[]; verification: unknown[] } = {
      user: [],
      session: [],
      account: [],
      verification: [],
    }
    const auth = betterAuth({
      database: memoryAdapter(db),
      emailAndPassword: { enabled: true },
      hooks: appAuth.options.hooks,
    })
    const app = createApp({ ...deps, handler: auth.handler, isProduction: true })
    const post = (name: string) =>
      app.request("/api/auth/sign-up/email", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ email: "new@b.test", password: "password1234", name }),
      })

    const blankSpaces = await post("   ")
    expect(blankSpaces.status).toBe(400)
    expect(await blankSpaces.json()).toMatchObject({ code: "INVALID_NAME" })

    const empty = await post("")
    expect(empty.status).toBe(400)
    expect(await empty.json()).toMatchObject({ code: "INVALID_NAME" })

    const oversized = await post("x".repeat(101))
    expect(oversized.status).toBe(400)
    expect(await oversized.json()).toMatchObject({ code: "INVALID_NAME" })

    expect(db.user).toHaveLength(0)
  })

  it("stores the trimmed name (#657)", async () => {
    const db: { user: Array<{ name: string }>; session: unknown[]; account: unknown[]; verification: unknown[] } = {
      user: [],
      session: [],
      account: [],
      verification: [],
    }
    const auth = betterAuth({
      database: memoryAdapter(db),
      emailAndPassword: { enabled: true },
      hooks: appAuth.options.hooks,
    })
    const app = createApp({ ...deps, handler: auth.handler, isProduction: true })

    const res = await app.request("/api/auth/sign-up/email", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ email: "maya@b.test", password: "password1234", name: "  Maya  " }),
    })
    expect(res.status).toBe(200)
    expect(db.user[0]?.name).toBe("Maya")
  })
})
