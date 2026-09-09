import { describe, expect, it } from "vitest"

process.env.ENV ??= "local"
process.env.BETTER_AUTH_SECRET ??= "test-secret-test-secret-test-secret"
process.env.BETTER_AUTH_URL ??= "http://localhost:5173"
process.env.WEB_BASE_URL ??= "http://localhost:5173"
process.env.APP_BASE_URL ??= "http://localhost:8000"
process.env.AUTH_DATABASE_URL ??= "postgresql://x@localhost/x"

const { createApp } = await import("./app.js")
const { sendMail } = await import("./email.js")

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

  it("healthz pings the database", async () => {
    let pinged = false
    const app = createApp({ ...deps, ping: async () => { pinged = true }, isProduction: true })
    expect((await app.request("/healthz")).status).toBe(200)
    expect(pinged).toBe(true)
  })
})
