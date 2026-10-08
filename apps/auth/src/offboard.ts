import type { GenericEndpointContext } from "better-auth"

type OrgEvent = { organization: { id: string } }

// Offboarding removes the people with the organization (#581): a member whose only organization was the deleted one
// loses their user, sessions and accounts, as the DPA promises. The members are read before the delete, which
// removes them. The API's app_user rows go in its tenant_delete job (migration 0581).
export function offboardHooks() {
  const members = new Map<string, string[]>()
  return {
    beforeDeleteOrganization: async ({ organization }: OrgEvent, ctx?: GenericEndpointContext) => {
      if (!ctx) return
      const rows = await ctx.context.adapter.findMany<{ userId: string }>({
        model: "member",
        where: [{ field: "organizationId", value: organization.id }],
        limit: 10_000,
      })
      members.set(organization.id, rows.map((row) => row.userId))
    },
    afterDeleteOrganization: async ({ organization }: OrgEvent, ctx?: GenericEndpointContext) => {
      const userIds = members.get(organization.id) ?? []
      members.delete(organization.id)
      if (!ctx) return
      for (const userId of userIds) {
        const elsewhere = await ctx.context.adapter.count({ model: "member", where: [{ field: "userId", value: userId }] })
        if (elsewhere > 0) continue
        await ctx.context.internalAdapter.deleteUserSessions(userId)
        await ctx.context.internalAdapter.deleteAccounts(userId)
        await ctx.context.internalAdapter.deleteUser(userId)
      }
    },
  }
}
