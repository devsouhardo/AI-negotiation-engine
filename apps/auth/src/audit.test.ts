import { betterAuth } from "better-auth"
import { memoryAdapter } from "better-auth/adapters/memory"
import { organization } from "better-auth/plugins/organization"
import { beforeEach, describe, expect, it, vi } from "vitest"

import { pgAuditWriter, teamAudit, type TeamAuditEvent } from "./audit.js"

// A fresh Better Auth on the memory adapter, wired with the audit hooks, so the test pins which organization
// calls produce which audit events and who they name as the actor. No database: the writer is a spy.
function buildAuth(write: (event: TeamAuditEvent) => Promise<void>) {
  const audit = teamAudit(write)
  return betterAuth({
    database: memoryAdapter({ user: [], session: [], account: [], verification: [], organization: [], member: [], invitation: [] }),
    emailAndPassword: { enabled: true },
    hooks: audit.hooks,
    plugins: [
      organization({
        sendInvitationEmail: async () => {},
        organizationHooks: audit.organizationHooks,
      }),
    ],
  })
}

type AuthInstance = ReturnType<typeof buildAuth>

async function signUp(auth: AuthInstance, email: string): Promise<{ userId: string; cookie: string }> {
  const res = await auth.api.signUpEmail({ body: { email, password: "password1234", name: email }, asResponse: true })
  const cookie = (res.headers.get("set-cookie") ?? "").split(";")[0] ?? ""
  const session = await auth.api.getSession({ headers: new Headers({ cookie }) })
  return { userId: session?.user.id ?? "", cookie }
}

function writer() {
  return vi.fn<(event: TeamAuditEvent) => Promise<void>>(async () => {})
}

function firstEvent(write: ReturnType<typeof writer>): TeamAuditEvent {
  const call = write.mock.calls[0]
  if (!call) throw new Error("audit write was not called")
  return call[0]
}

describe("teamAudit", () => {
  it("invite, resend and cancel each write one audit event with the inviter as actor", async () => {
    const write = writer()
    const auth = buildAuth(write)
    const owner = await signUp(auth, "owner@b.test")
    const headers = new Headers({ cookie: owner.cookie })
    const org = await auth.api.createOrganization({ body: { name: "Org", slug: "org" }, headers })

    const invitation = await auth.api.createInvitation({
      body: { email: "buyer@b.test", role: "member", organizationId: org!.id },
      headers,
    })
    expect(write).toHaveBeenCalledTimes(1)
    expect(firstEvent(write)).toMatchObject({
      action: "invitation.create",
      entityType: "invitation",
      entityId: invitation.id,
      organizationId: org!.id,
      actorAuthUserId: owner.userId,
      after: { email: "buyer@b.test", role: "member", actor_auth_user_id: owner.userId },
    })

    write.mockClear()
    await auth.api.createInvitation({
      body: { email: "buyer@b.test", role: "member", organizationId: org!.id, resend: true },
      headers,
    })
    expect(write).toHaveBeenCalledTimes(1)
    expect(firstEvent(write)).toMatchObject({ action: "invitation.resend", entityType: "invitation" })

    write.mockClear()
    await auth.api.cancelInvitation({ body: { invitationId: invitation.id }, headers })
    expect(write).toHaveBeenCalledTimes(1)
    expect(firstEvent(write)).toMatchObject({
      action: "invitation.cancel",
      entityId: invitation.id,
      before: { status: "pending" },
      after: { status: "canceled" },
    })
  })

  it("promote writes member.update_role with the previous and the new role", async () => {
    const write = writer()
    const auth = buildAuth(write)
    const owner = await signUp(auth, "owner@b.test")
    const headers = new Headers({ cookie: owner.cookie })
    const org = await auth.api.createOrganization({ body: { name: "Org", slug: "org" }, headers })
    const buyer = await signUp(auth, "buyer@b.test")
    const member = await auth.api.addMember({
      body: { userId: buyer.userId, organizationId: org!.id, role: "member" },
      headers,
    })

    write.mockClear()
    await auth.api.updateMemberRole({
      body: { memberId: member!.id, role: "admin", organizationId: org!.id },
      headers,
    })
    expect(write).toHaveBeenCalledTimes(1)
    expect(firstEvent(write)).toMatchObject({
      action: "member.update_role",
      entityType: "member",
      entityId: member!.id,
      actorAuthUserId: owner.userId,
      before: { role: "member" },
      after: { role: "admin" },
    })
  })

  it("remove writes member.remove with the removed member's role", async () => {
    const write = writer()
    const auth = buildAuth(write)
    const owner = await signUp(auth, "owner@b.test")
    const headers = new Headers({ cookie: owner.cookie })
    const org = await auth.api.createOrganization({ body: { name: "Org", slug: "org" }, headers })
    const buyer = await signUp(auth, "buyer@b.test")
    const member = await auth.api.addMember({
      body: { userId: buyer.userId, organizationId: org!.id, role: "member" },
      headers,
    })

    write.mockClear()
    await auth.api.removeMember({
      body: { memberIdOrEmail: member!.id, organizationId: org!.id },
      headers,
    })
    expect(write).toHaveBeenCalledTimes(1)
    expect(firstEvent(write)).toMatchObject({
      action: "member.remove",
      entityType: "member",
      entityId: member!.id,
      actorAuthUserId: owner.userId,
      before: { role: "member", userId: buyer.userId, actor_auth_user_id: owner.userId },
      after: null,
    })
  })

  it("a refused change writes nothing", async () => {
    const write = writer()
    const auth = buildAuth(write)
    const owner = await signUp(auth, "owner@b.test")
    const headers = new Headers({ cookie: owner.cookie })
    const org = await auth.api.createOrganization({ body: { name: "Org", slug: "org" }, headers })
    const ownerMember = await auth.api.getActiveMember({ headers })

    write.mockClear()
    // Removing the only owner is refused by the server; no change, so no audit row.
    await expect(
      auth.api.removeMember({ body: { memberIdOrEmail: ownerMember!.id, organizationId: org!.id }, headers }),
    ).rejects.toBeDefined()
    expect(write).not.toHaveBeenCalled()
  })

  it("a failing audit write does not fail the request", async () => {
    const write = vi.fn(async () => {
      throw new Error("db down")
    })
    const auth = buildAuth(write)
    const owner = await signUp(auth, "owner@b.test")
    const headers = new Headers({ cookie: owner.cookie })
    const org = await auth.api.createOrganization({ body: { name: "Org", slug: "org" }, headers })

    const res = await auth.api.createInvitation({
      body: { email: "buyer@b.test", role: "member", organizationId: org!.id },
      headers,
      asResponse: true,
    })
    expect(res.status).toBe(200)
    expect(write).toHaveBeenCalledTimes(1)
  })
})

describe("pgAuditWriter", () => {
  let query: ReturnType<typeof vi.fn>

  beforeEach(() => {
    query = vi.fn(async () => ({ rows: [] }))
  })

  it("inserts into public.audit_log scoped to the organization's tenant", async () => {
    const write = pgAuditWriter(query as unknown as (sql: string, params: unknown[]) => Promise<unknown>)
    await write({
      action: "member.update_role",
      entityType: "member",
      entityId: "018f6f3a-1b2c-7d4e-8f90-1234567890ab",
      organizationId: "org-123",
      actorAuthUserId: "user-abc",
      before: { role: "member" },
      after: { role: "admin" },
    })
    expect(query).toHaveBeenCalledTimes(1)
    const call = query.mock.calls[0]
    if (!call) throw new Error("query was not called")
    const [sql, params] = call as [string, unknown[]]
    expect(sql).toContain("public.audit_log")
    expect(sql).toContain("public.tenant t where t.auth_org_id = $7")
    expect(params).toEqual([
      "user-abc",
      "member.update_role",
      "member",
      "018f6f3a-1b2c-7d4e-8f90-1234567890ab",
      JSON.stringify({ role: "member" }),
      JSON.stringify({ role: "admin" }),
      "org-123",
    ])
  })

  it("passes SQL null for a null before and null for a non-UUID entity id", async () => {
    const write = pgAuditWriter(query as unknown as (sql: string, params: unknown[]) => Promise<unknown>)
    await write({
      action: "member.remove",
      entityType: "member",
      entityId: "not-a-uuid",
      organizationId: "org-123",
      actorAuthUserId: "user-abc",
      before: { role: "member" },
      after: null,
    })
    const call = query.mock.calls[0]
    if (!call) throw new Error("query was not called")
    const params = call[1] as unknown[]
    expect(params[3]).toBeNull() // non-UUID entity id becomes NULL
    expect(params[5]).toBeNull() // after: null becomes SQL null, not the string "null"
  })
})
