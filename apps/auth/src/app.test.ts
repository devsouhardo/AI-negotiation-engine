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
