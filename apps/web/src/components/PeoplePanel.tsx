import { useState } from "react";
import type { ReactElement, SyntheticEvent } from "react";

import { buttonClass } from "@/components/ui/button";
import { StatusDot } from "@/components/ui/status";
import { formatTenantDate } from "@/lib/tenantTime";

// APRON exposes two roles. Better Auth stores owner, admin and member; owner and admin map to APRON admin,
// member to APRON buyer. The form only ever sends admin or member.
export type InviteRole = "admin" | "member";

export type PeopleMember = {
  id: string;
  role: string;
  userId: string;
  user: { name: string; email: string };
};

export type PeopleInvitation = {
  id: string;
  email: string;
  role: string;
  status: string;
  expiresAt: Date | string;
};

export type PeopleActions = {
  invite: (email: string, role: InviteRole, resend?: boolean) => Promise<void>;
  cancel: (invitationId: string) => Promise<void>;
  changeRole: (memberId: string, role: InviteRole) => Promise<void>;
  remove: (memberId: string) => Promise<void>;
};

type Props = {
  members: PeopleMember[];
  invitations: PeopleInvitation[];
  currentUserId?: string | undefined;
  canManage: boolean;
  actions: PeopleActions;
  timezone?: string | undefined;
};

const ROLE_LABEL: Partial<Record<string, string>> = { owner: "Owner", admin: "Admin" };
const ROW = "flex flex-wrap items-center gap-x-3 gap-y-1 border-b border-line/50 py-2";
const NAME = "w-[150px] truncate";
const EMAIL = "w-[270px] max-w-full truncate font-mono text-mut";
const CONTROL = "rounded-md border border-line bg-bg px-2.5 py-1 text-fg";

function errorMessage(error: unknown, fallback: string): string {
  if (error instanceof Error && error.message.trim() !== "") return error.message;
  return fallback;
}

/** Setup's People list: members with their role, pending invitations, and the invite row for an admin. */
export function PeoplePanel({ members, invitations, currentUserId, canManage, actions, timezone }: Props): ReactElement {
  const [error, setError] = useState<string | null>(null);
  const [inviteError, setInviteError] = useState<string | null>(null);
  // The member whose Remove is waiting for its second click; nothing is removed on one click.
  const [removing, setRemoving] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [email, setEmail] = useState("");
  const [inviteRole, setInviteRole] = useState<InviteRole>("member");

  async function run(action: () => Promise<void>, fallback: string): Promise<void> {
    setBusy(true);
    setError(null);
    try {
      await action();
    } catch (e) {
      setError(errorMessage(e, fallback));
    } finally {
      setBusy(false);
    }
  }

  async function onInvite(event: SyntheticEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault();
    const address = email.trim();
    if (address === "") return;
    setBusy(true);
    setInviteError(null);
    try {
      await actions.invite(address, inviteRole);
      setEmail("");
    } catch (e) {
      setInviteError(errorMessage(e, "The invitation could not be sent."));
    } finally {
      setBusy(false);
    }
  }

  const pendingInvitations = invitations.filter((invitation) => invitation.status === "pending");
  // The placeholder uses the workspace's own domain, e.g. name@harborfresh.example.
  const domain = members.find((member) => member.userId === currentUserId)?.user.email.split("@")[1];

  return (
    <div className="text-xs">
      {members.map((member) => {
        const manageable = canManage && member.role !== "owner" && member.userId !== currentUserId;
        const promote: InviteRole = member.role === "admin" ? "member" : "admin";
        return (
          <div key={member.id} data-testid={`member-row-${member.id}`} className={ROW}>
            <span className={NAME}>{member.user.name || member.user.email}</span>
            <span className={EMAIL}>{member.user.email}</span>
            <span>{ROLE_LABEL[member.role] ?? "Buyer"}</span>
            {member.userId === currentUserId ? <span className="text-dim">you</span> : null}
            {manageable ? (
              <span className="ml-auto flex flex-wrap items-center gap-2">
                {removing === member.id ? (
                  <>
                    <span className="text-mut">Remove? They lose access now.</span>
                    <button
                      type="button"
                      className={buttonClass("danger", "sm")}
                      disabled={busy}
                      onClick={() => {
                        setRemoving(null);
                        void run(() => actions.remove(member.id), "The member could not be removed.");
                      }}
                    >
                      Remove
                    </button>
                    <button
                      type="button"
                      className={buttonClass("ghost", "sm")}
                      onClick={() => {
                        setRemoving(null);
                      }}
                    >
                      Keep
                    </button>
                  </>
                ) : (
                  <>
                    <button
                      type="button"
                      className={buttonClass("secondary", "sm")}
                      disabled={busy}
                      onClick={() => {
                        void run(() => actions.changeRole(member.id, promote), "The role could not be changed.");
                      }}
                    >
                      {promote === "admin" ? "Make admin" : "Make buyer"}
                    </button>
                    <button
                      type="button"
                      className={buttonClass("danger", "sm")}
                      disabled={busy}
                      onClick={() => {
                        setRemoving(member.id);
                      }}
                    >
                      Remove
                    </button>
                  </>
                )}
              </span>
            ) : null}
          </div>
        );
      })}

      {pendingInvitations.map((invitation) => {
        const role: InviteRole = invitation.role === "admin" ? "admin" : "member";
        return (
          <div key={invitation.id} data-testid={`invitation-row-${invitation.id}`} className={ROW}>
            <StatusDot tone="idle" className={NAME}>
              Invited
            </StatusDot>
            <span className={EMAIL}>{invitation.email}</span>
            <span>{role === "admin" ? "Admin" : "Buyer"}</span>
            <span className="text-dim">
              expires{" "}
              {/* Better Auth's client may hand back a Date; the tenantTime formatter takes its JSON string. */}
              {formatTenantDate(
                invitation.expiresAt instanceof Date ? invitation.expiresAt.toJSON() : invitation.expiresAt,
                timezone,
                { month: "short", day: "numeric" },
              )}
            </span>
            {canManage ? (
              <span className="ml-auto flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  className={buttonClass("secondary", "sm")}
                  disabled={busy}
                  onClick={() => {
                    void run(() => actions.invite(invitation.email, role, true), "The invitation could not be resent.");
                  }}
                >
                  Resend
                </button>
                <button
                  type="button"
                  className={buttonClass("ghost", "sm")}
                  disabled={busy}
                  onClick={() => {
                    void run(() => actions.cancel(invitation.id), "The invitation could not be cancelled.");
                  }}
                >
                  Cancel
                </button>
              </span>
            ) : null}
          </div>
        );
      })}

      {canManage ? (
        <form
          aria-label="Invite member"
          onSubmit={(event) => {
            void onInvite(event);
          }}
          className="py-2.5"
        >
          <div className="flex flex-wrap items-center gap-2">
            <input
              type="email"
              required
              aria-label="Email"
              placeholder={`name@${domain ?? "company.com"}`}
              value={email}
              aria-invalid={inviteError !== null}
              aria-describedby={inviteError === null ? undefined : "invite-error"}
              onChange={(event) => {
                setEmail(event.target.value);
                setInviteError(null);
              }}
              className={`${CONTROL} w-[270px] max-w-full placeholder:text-dim aria-[invalid=true]:border-bad`}
            />
            <select
              aria-label="Role"
              value={inviteRole}
              onChange={(event) => {
                setInviteRole(event.target.value === "admin" ? "admin" : "member");
              }}
              className={`${CONTROL} w-[100px]`}
            >
              <option value="member">Buyer</option>
              <option value="admin">Admin</option>
            </select>
            <button type="submit" className={buttonClass("secondary")} disabled={busy}>
              Invite
            </button>
          </div>
          {inviteError === null ? null : (
            <p id="invite-error" role="alert" className="mt-1 text-[11.5px] text-bad">
              {inviteError}
            </p>
          )}
        </form>
      ) : null}

      {error === null ? null : (
        <p role="alert" className="mt-2 text-bad">
          {error}
        </p>
      )}
    </div>
  );
}
