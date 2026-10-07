import { afterAll, beforeAll, describe, expect, it } from "vitest"

const dbUrl = process.env.AUTH_DATABASE_URL_TEST
process.env.ENV ??= "local"
process.env.BETTER_AUTH_SECRET ??= "test-secret-test-secret-test-secret"
process.env.BETTER_AUTH_URL ??= "http://localhost:5173"
process.env.WEB_BASE_URL ??= "http://localhost:5173"
process.env.APP_BASE_URL ??= "http://localhost:8000"
process.env.AUTH_DATABASE_URL = dbUrl ?? "postgresql://x@localhost/x"

const { auth, pool, pgTypes } = await import("./auth.js")
const { migrate } = await import("./migrate.js")

describe("auth rate limiting", () => {
  it("the pool parses int8 as a number (#669)", () => {
    expect((pgTypes.getTypeParser(20, "text") as unknown as (val: string) => unknown)("1759800000000")).toBe(1759800000000)
    expect((pgTypes.getTypeParser(1700, "text") as unknown as (val: string) => unknown)("1.50")).toBe("1.50")
  })

  describe.skipIf(!dbUrl)("with real database", () => {
    const ip = `10.69.${Math.floor(Math.random() * 250) + 1}.${Math.floor(Math.random() * 250) + 1}`

    beforeAll(async () => {
      await migrate()
    })

    afterAll(async () => {
      await pool.query('delete from "rateLimit" where key like \'%\' || $1 || \'%\'', [ip])
      await pool.end()
    })

    it("the 4th sign-in within the window returns X-Retry-After between 1 and 10", async () => {
      const responses: Response[] = []
      for (let i = 0; i < 4; i++) {
        const res = await auth.handler(
          new Request("http://localhost:5173/api/auth/sign-in/email", {
            method: "POST",
            headers: {
              "content-type": "application/json",
              origin: "http://localhost:5173",
              "x-forwarded-for": ip,
            },
            body: JSON.stringify({ email: "nobody-669@b.test", password: "password1234" }),
          }),
        )
        responses.push(res)
      }

      for (let i = 0; i < 3; i++) {
        expect(responses[i]?.status).not.toBe(429)
      }

      const fourth = responses[3]
      expect(fourth).toBeDefined()
      expect(fourth!.status).toBe(429)
      const retryAfter = Number(fourth!.headers.get("x-retry-after"))
      expect(retryAfter).toBeGreaterThanOrEqual(1)
      expect(retryAfter).toBeLessThanOrEqual(10)
    })
  })
})
