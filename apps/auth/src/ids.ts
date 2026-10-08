// Better Auth stores ids as Postgres uuid (auth.ts generateId) but forwards request ids unvalidated, so a
// malformed one surfaces as a 500 from the driver (#656). These are the id fields organization routes take.
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i
const ID_FIELDS = ["organizationId", "memberId", "invitationId", "teamId", "userId"] as const

export function isUuid(value: string): boolean {
  return UUID.test(value)
}

// Returns the name of the first field that is present and not a UUID, or null.
export function invalidIdField(path: string, fields: Record<string, unknown>): string | null {
  const normalizedPath = path.replace(/\/+$/, "")
  const checkId = normalizedPath.endsWith("/organization/get-invitation")
  const fieldNames: readonly string[] = [
    ...ID_FIELDS,
    ...(checkId ? ["id"] : []),
    "memberIdOrEmail",
  ]

  for (const name of fieldNames) {
    const val = fields[name]
    if (val === undefined || val === null) {
      continue
    }
    if (name === "memberIdOrEmail") {
      if (typeof val === "string") {
        if (!val.includes("@") && !isUuid(val)) {
          return name
        }
      }
      continue
    }
    if (typeof val === "string") {
      if (!isUuid(val)) {
        return name
      }
    } else if (Array.isArray(val)) {
      for (const item of val) {
        if (typeof item === "string" && !isUuid(item)) {
          return name
        }
      }
    }
  }

  return null
}

// Postgres text cannot hold NUL (0x00), so one anywhere in a request surfaces as a 500 from the driver (#675).
export function hasNul(value: unknown): boolean {
  if (typeof value === "string") return value.includes("\u0000")
  if (Array.isArray(value)) return value.some(hasNul)
  if (typeof value === "object" && value !== null) return Object.entries(value).some(([k, v]) => hasNul(k) || hasNul(v))
  return false
}
