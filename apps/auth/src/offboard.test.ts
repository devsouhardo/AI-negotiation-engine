import { betterAuth } from "better-auth"
import { memoryAdapter } from "better-auth/adapters/memory"
import { organization } from "better-auth/plugins/organization"
import { describe, expect, it } from "vitest"

import { offboardHooks } from "./offboard.js"

type Row = Record<string, unknown>

describe("organization delete", () => {
  it("removes the user, sessions and accounts of members with no other organization (#581)", async () => {
    const rows = (): Row[] => []
    const db = { user: rows(), session: rows(), account: rows(), verification: rows(), organization: rows(), member: rows(), invitation: rows() }
    const auth = betterAuth({
      database: memoryAdapter(db),
      advanced: { database: { generateId: "uuid" } },
      emailAndPassword: { enabled: true },
      plugins: [organization({ organizationHooks: offboardHooks() })],
    })
    const post = (path: string, body: object, cookie = "") =>
      auth.handler(
        new Request(`http://localhost:3000/api/auth${path}`, {
          method: "POST",
          headers: { "content-type": "application/json", cookie },
          body: JSON.stringify(body),
        }),
      )
    async function signUp(email: string): Promise<{ id: string; cookie: string }> {
      const res = await post("/sign-up/email", { email, password: "password1234", name: email })
      const { user } = (await res.json()) as { user: { id: string } }
      return { id: user.id, cookie: res.headers.getSetCookie().map((c) => c.split(";")[0]).join("; ") }
    }
    async function createOrg(cookie: string, slug: string): Promise<string> {
      const res = await post("/organization/create", { name: slug, slug }, cookie)
      return ((await res.json()) as { id: string }).id
    }

    const owner = await signUp("owner@b.test")
    const solo = await signUp("solo@b.test")
    const shared = await signUp("shared@b.test")
    const leaving = await createOrg(owner.cookie, "leaving")
    await createOrg(shared.cookie, "staying")
    for (const user of [solo, shared]) {
      await auth.api.addMember({ body: { userId: user.id, organizationId: leaving, role: "member" } })
    }

    const res = await post("/organization/delete", { organizationId: leaving }, owner.cookie)

    expect(res.status).toBe(200)
    const userIds = db.user.map((u) => u.id)
    expect(userIds).toEqual([shared.id])
    expect(db.session.map((s) => s.userId)).toEqual([shared.id])
    expect(db.account.map((a) => a.userId)).toEqual([shared.id])
  })
})
