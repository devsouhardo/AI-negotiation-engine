import { describe, expect, it } from "vitest"

import { buildClaims, strongestRole } from "./claims.js"

const user = { id: "u1", email: "buyer@harborfresh.test", name: "Buyer" }

describe("claims", () => {
  it("includes org_id and org_role of the active organization", () => {
    expect(buildClaims(user, { organizationId: "o1", role: "member" })).toEqual({
      sub: "u1",
      email: "buyer@harborfresh.test",
      name: "Buyer",
      is_operator: false,
      org_id: "o1",
      org_role: "member",
    })
  })

  it("omits org claims when no organization is active", () => {
    const c = buildClaims({ ...user, is_operator: true }, null)
    expect(c).toEqual({ sub: "u1", email: user.email, name: "Buyer", is_operator: true })
    expect("org_id" in c).toBe(false)
  })

  it("picks the strongest of several roles", () => {
    expect(strongestRole(["member", "admin"])).toBe("admin")
    expect(strongestRole(["admin", "owner"])).toBe("owner")
    expect(strongestRole(["editor"])).toBe("member")
  })
})
