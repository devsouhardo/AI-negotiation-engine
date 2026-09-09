// Pure pieces of the JWT contract with the API (apps/api/app/auth). Kept free of Better Auth types so they
// can be unit tested and so the claim names stay in one place.
export type OrgRole = "owner" | "admin" | "member"

export type Claims = {
  sub: string
  email: string
  name: string
  is_operator: boolean
  org_id?: string
  org_role?: OrgRole
}

type UserLike = { id: string; email: string; name: string; is_operator?: boolean | null }

export function buildClaims(user: UserLike, membership: { organizationId: string; role: string } | null): Claims {
  const claims: Claims = { sub: user.id, email: user.email, name: user.name, is_operator: user.is_operator === true }
  if (membership) {
    claims.org_id = membership.organizationId
    // The organization plugin stores several roles comma separated; the API only needs the strongest one.
    claims.org_role = strongestRole(membership.role.split(","))
  }
  return claims
}

export function strongestRole(roles: string[]): OrgRole {
  if (roles.includes("owner")) return "owner"
  if (roles.includes("admin")) return "admin"
  return "member"
}
