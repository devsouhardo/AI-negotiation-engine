import { betterAuth } from "better-auth"
import { memoryAdapter } from "better-auth/adapters/memory"
import { describe, expect, it, vi } from "vitest"

// Resend send resolves with the 422 error Resend produces when AUTH_FROM is unverified (e.g. apron@localhost).
const send = vi.hoisted(() =>
  vi.fn(async (): Promise<{ error: { message: string } | null }> => ({
    error: { message: "Invalid `from` field" },
  })),
)
vi.mock("resend", () => ({ Resend: class { emails = { send } } }))

process.env.ENV = "local"
process.env.BETTER_AUTH_SECRET ??= "test-secret-test-secret-test-secret"
process.env.BETTER_AUTH_URL ??= "http://localhost:5173"
process.env.WEB_BASE_URL ??= "http://localhost:5173"
process.env.APP_BASE_URL ??= "http://localhost:8000"
process.env.AUTH_DATABASE_URL ??= "postgresql://x@localhost/x"
process.env.RESEND_API_KEY = "re_test"
delete process.env.AUTH_SEND_MAIL

const { createApp } = await import("./app.js")
const { sendMail } = await import("./email.js")

const deps = {
  handler: async () => new Response("auth", { status: 200 }),
  ping: async () => {},
  deleteUser: async () => {},
  invitationPreview: async () => null,
}

describe("email", () => {
  it("with ENV=local and a key set but no opt-in, sign-up succeeds and the outbox has the link", async () => {
    const auth = betterAuth({
      database: memoryAdapter({ user: [], session: [], account: [], verification: [] }),
      emailAndPassword: {
        enabled: true,
      },
      emailVerification: {
        sendOnSignUp: true,
        sendVerificationEmail: ({ user, url }) => sendMail({ to: user.email, kind: "verification", url, subject: "s", text: "t" }),
      },
    })
    const app = createApp({ ...deps, handler: auth.handler, isProduction: false })
    const res = await app.request("/api/auth/sign-up/email", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ email: "new@b.test", password: "password1234", name: "New" }),
    })

    expect(res.status).toBe(200)

    const outboxRes = await app.request("/api/auth/testing/outbox?email=new@b.test&kind=verification")
    expect(outboxRes.status).toBe(200)
    const outboxData = (await outboxRes.json()) as { url: string }
    expect(typeof outboxData.url).toBe("string")
    expect(outboxData.url).toContain("verify-email")

    expect(send).not.toHaveBeenCalled()
  })
})
