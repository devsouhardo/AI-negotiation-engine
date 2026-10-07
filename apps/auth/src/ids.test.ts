import { describe, expect, it } from "vitest"

import { invalidIdField, isUuid } from "./ids.js"

describe("isUuid", () => {
  it("accepts lowercase, uppercase and mixed-case UUIDs", () => {
    expect(isUuid("12345678-1234-1234-1234-123456789abc")).toBe(true)
    expect(isUuid("12345678-1234-1234-1234-123456789ABC")).toBe(true)
    expect(isUuid("A1B2C3D4-E5F6-7A8B-9C0D-1E2F3A4B5C6D")).toBe(true)
  })

  it("rejects malformed strings", () => {
    expect(isUuid("")).toBe(false)
    expect(isUuid("not-a-uuid")).toBe(false)
    expect(isUuid("12345678-1234-1234-1234-123456789ab")).toBe(false)
    expect(isUuid("12345678-1234-1234-1234-123456789abcd")).toBe(false)
    expect(isUuid(" 12345678-1234-1234-1234-123456789abc ")).toBe(false)
  })
})

describe("invalidIdField", () => {
  const validUuid = "12345678-1234-1234-1234-123456789abc"

  it("returns null for valid UUID fields", () => {
    expect(invalidIdField("/api/auth/organization/accept-invitation", { invitationId: validUuid })).toBeNull()
    expect(invalidIdField("/api/auth/organization/set-active", { organizationId: validUuid })).toBeNull()
  })

  it("returns null when id fields are null or undefined", () => {
    expect(invalidIdField("/api/auth/organization/set-active", { organizationId: null })).toBeNull()
    expect(invalidIdField("/api/auth/organization/set-active", {})).toBeNull()
  })

  it("identifies invalid id fields", () => {
    expect(invalidIdField("/api/auth/organization/accept-invitation", { invitationId: "accept-invitation" })).toBe("invitationId")
    expect(invalidIdField("/api/auth/organization/accept-invitation", { invitationId: "" })).toBe("invitationId")
    expect(invalidIdField("/api/auth/organization/set-active", { organizationId: "bad-id" })).toBe("organizationId")
  })

  it("checks teamId array elements", () => {
    expect(invalidIdField("/api/auth/organization/invite-member", { teamId: [validUuid] })).toBeNull()
    expect(invalidIdField("/api/auth/organization/invite-member", { teamId: [validUuid, "x"] })).toBe("teamId")
  })

  it("checks id only on get-invitation path", () => {
    expect(invalidIdField("/api/auth/organization/get-invitation", { id: "not-uuid" })).toBe("id")
    expect(invalidIdField("/api/auth/organization/get-invitation/", { id: "not-uuid" })).toBe("id")
    expect(invalidIdField("/api/auth/organization/other", { id: "not-uuid" })).toBeNull()
  })

  it("validates memberIdOrEmail only when not an email", () => {
    expect(invalidIdField("/api/auth/organization/remove-member", { memberIdOrEmail: "user@example.com" })).toBeNull()
    expect(invalidIdField("/api/auth/organization/remove-member", { memberIdOrEmail: validUuid })).toBeNull()
    expect(invalidIdField("/api/auth/organization/remove-member", { memberIdOrEmail: "not-uuid-or-email" })).toBe("memberIdOrEmail")
  })

  it("skips non-string, non-array types", () => {
    expect(invalidIdField("/api/auth/organization/set-active", { organizationId: 12345 })).toBeNull()
    expect(invalidIdField("/api/auth/organization/set-active", { organizationId: { nested: true } })).toBeNull()
  })
})
