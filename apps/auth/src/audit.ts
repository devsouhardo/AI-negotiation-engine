import { createAuthMiddleware, getSessionFromCtx, isAPIError } from "better-auth/api"

// Team changes (invite, resend, cancel, accept, role change, removal) happen only in this service: the API
// never sees them, it only mirrors the role into membership on the next request. Golden rule 10 wants an audit
// row for each, so it is written here, in the one place that sees every change and the real actor's session.
// This file is pure (no env, no database, no auth instance) so the hooks can be tested without a database.

export type TeamAuditAction =
  | "invitation.create"
  | "invitation.resend"
  | "invitation.cancel"
  | "invitation.accept"
  | "member.update_role"
  | "member.remove"

export type TeamAuditEvent = {
  action: TeamAuditAction
  entityType: "invitation" | "member"
  entityId: string // auth invitation.id or member.id
  organizationId: string // auth organization id = tenant.auth_org_id
  actorAuthUserId: string // session.user.id of whoever made the call
  before: Record<string, unknown> | null
  after: Record<string, unknown> | null
}

export type AuditWriter = (event: TeamAuditEvent) => Promise<void>

const AUDITED_PATHS = new Set<string>([
  "/organization/invite-member",
  "/organization/cancel-invitation",
  "/organization/accept-invitation",
  "/organization/update-member-role",
  "/organization/remove-member",
])

type Invitation = { id: string; email: string; role: string; status: string; organizationId: string; expiresAt?: unknown }
type Member = { id: string; userId: string; role: string; organizationId: string; user?: { email?: string } }

// Everything but the actor: the actor comes from the request session, which only the after hook can read.
type EventCore = Omit<TeamAuditEvent, "actorAuthUserId">

function describe(path: string, returned: Record<string, unknown>, resend: boolean, previousRole: string | undefined): EventCore | null {
  switch (path) {
    case "/organization/invite-member": {
      const inv = returned as unknown as Invitation
      return {
        action: resend ? "invitation.resend" : "invitation.create",
        entityType: "invitation",
        entityId: inv.id,
        organizationId: inv.organizationId,
        before: null,
        after: { email: inv.email, role: inv.role, status: inv.status, expiresAt: inv.expiresAt ?? null },
      }
    }
    case "/organization/cancel-invitation": {
      const inv = returned as unknown as Invitation
      return {
        action: "invitation.cancel",
        entityType: "invitation",
        entityId: inv.id,
        organizationId: inv.organizationId,
        before: { email: inv.email, role: inv.role, status: "pending" },
        after: { email: inv.email, role: inv.role, status: "canceled" },
      }
    }
    case "/organization/accept-invitation": {
      const { invitation, member } = returned as unknown as { invitation: Invitation; member: Member }
      return {
        action: "invitation.accept",
        entityType: "member",
        entityId: member.id,
        organizationId: member.organizationId,
        before: null,
        after: { email: invitation.email, role: member.role },
      }
    }
    case "/organization/update-member-role": {
      const member = returned as unknown as Member
      const email = member.user?.email ?? null
      return {
        action: "member.update_role",
        entityType: "member",
        entityId: member.id,
        organizationId: member.organizationId,
        before: { role: previousRole ?? null, email },
        after: { role: member.role, email },
      }
    }
    case "/organization/remove-member": {
      // remove-member returns the pre-removal member without its user (the handler strips it when it finds the
      // member by id), so the row carries the role and the userId, not the email.
      const { member } = returned as unknown as { member: Member }
      return {
        action: "member.remove",
        entityType: "member",
        entityId: member.id,
        organizationId: member.organizationId,
        before: { role: member.role, userId: member.userId },
        after: null,
      }
    }
    default:
      return null
  }
}

export function teamAudit(write: AuditWriter) {
  // update-member-role is the one call whose after hook cannot see the previous role: the handler returns only
  // the updated member. The organization hook does see it, so it stashes it here for the after hook to consume.
  // Written and read within one request, so it does not leak across requests.
  const previousRoles = new Map<string, string>()

  const after = createAuthMiddleware(async (ctx) => {
    const path = ctx.path
    if (!AUDITED_PATHS.has(path)) return

    const body = ctx.body as { memberId?: string; resend?: boolean } | undefined

    let previousRole: string | undefined
    if (path === "/organization/update-member-role" && body?.memberId) {
      // Read then clear, even on a failed call, so the map never grows.
      previousRole = previousRoles.get(body.memberId)
      previousRoles.delete(body.memberId)
    }

    const returned = ctx.context.returned
    // A failed call returns an APIError (or nothing meaningful): no change was made, so no row.
    if (isAPIError(returned) || typeof returned !== "object" || returned === null) return

    const actorAuthUserId = (await getSessionFromCtx(ctx))?.user.id
    if (!actorAuthUserId) return

    const core = describe(path, returned as Record<string, unknown>, body?.resend === true, previousRole)
    if (!core) return

    // Name the actor inside the payload too, so the row still says who acted even before they have an app_user row.
    const before = core.before
    const after = core.after
    const event: TeamAuditEvent = {
      ...core,
      actorAuthUserId,
      before: after === null && before !== null ? { ...before, actor_auth_user_id: actorAuthUserId } : before,
      after: after !== null ? { ...after, actor_auth_user_id: actorAuthUserId } : after,
    }

    try {
      await write(event)
    } catch (e) {
      // A committed auth change must not become a 500 because its audit write failed (the caller would retry an
      // already-applied invite or removal). Log it and keep the success response.
      console.error(JSON.stringify({ event: "audit_write_failed", action: event.action, organizationId: event.organizationId, error: String(e) }))
    }
  })

  return {
    hooks: { after },
    organizationHooks: {
      afterUpdateMemberRole: async ({ member, previousRole }: { member: { id: string }; previousRole: string }) => {
        previousRoles.set(member.id, previousRole)
      },
    },
  }
}

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i

// Auth ids are UUIDs (advanced.database.generateId "uuid"); the guard only keeps an old non-UUID id from
// breaking the ::uuid cast.
function uuidOrNull(value: string): string | null {
  return UUID_RE.test(value) ? value : null
}

// One statement. It writes zero rows when the organization has no provisioned tenant yet (no tenant to scope to;
// a NULL-tenant row would be globally visible per migration 0195). Everything is schema-qualified because the
// pool's search_path is auth. actor_id is null when the actor has no app_user row; after/before still name them.
export function pgAuditWriter(query: (sql: string, params: unknown[]) => Promise<unknown>): AuditWriter {
  return async (event) => {
    await query(
      `insert into public.audit_log (id, tenant_id, actor_type, actor_id, action, entity_type, entity_id, before, after)
       select uuidv7(), t.id, 'user',
              (select u.id from public.app_user u where u.auth_user_id = $1),
              $2, $3, $4::uuid, $5::jsonb, $6::jsonb
       from public.tenant t where t.auth_org_id = $7`,
      [
        event.actorAuthUserId,
        event.action,
        event.entityType,
        uuidOrNull(event.entityId),
        event.before === null ? null : JSON.stringify(event.before),
        event.after === null ? null : JSON.stringify(event.after),
        event.organizationId,
      ],
    )
  }
}
