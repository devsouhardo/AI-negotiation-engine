import { useState } from "react";
import type { ReactElement, SyntheticEvent } from "react";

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
};

function roleDescription(role: string): string {
  return role === "owner" || role === "admin"
    ? "admin: approves High risk, edits policy"
    : "buyer: reviews, drafts, sends, approves Medium";
}

function errorMessage(error: unknown, fallback: string): string {
  if (error instanceof Error && error.message.trim() !== "") return error.message;
  return fallback;
}

export function PeoplePanel({ members, invitations, currentUserId, canManage, actions }: Props): ReactElement {
  const [error, setError] = useState<string | null>(null);
  // The id of the row and the kind of action awaiting its second click; cleared on confirm or cancel.
  const [pending, setPending] = useState<{ id: string; kind: "admin" | "member" | "remove" } | null>(null);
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
    await run(async () => {
      await actions.invite(address, inviteRole);
      setEmail("");
    }, "The invitation could not be sent.");
  }

  async function confirm(member: PeopleMember, kind: "admin" | "member" | "remove"): Promise<void> {
    setPending(null);
    if (kind === "remove") await run(() => actions.remove(member.id), "The member could not be removed.");
    else await run(() => actions.changeRole(member.id, kind), "The role could not be changed.");
  }

  const pendingInvitations = invitations.filter((invitation) => invitation.status === "pending");

  return (
    <div className="space-y-4 text-xs">
      <div className="space-y-2">
        {members.map((member) => {
          const manageable = canManage && member.role !== "owner" && member.userId !== currentUserId;
          const promote: InviteRole = member.role === "admin" ? "member" : "admin";
          const promoteLabel = promote === "admin" ? "Make admin" : "Make buyer";
          const confirming = pending?.id === member.id;
          return (
            <div key={member.id} data-testid={`member-row-${member.id}`} className="flex justify-between items-center gap-4">
              <span>{member.user.name || member.user.email}</span>
              <span className="flex items-center gap-3">
                <span className="text-mut">{roleDescription(member.role)}</span>
                {manageable && !confirming && (
                  <>
                    <button
                      type="button"
                      className="px-2 py-0.5 border border-line disabled:opacity-50"
                      disabled={busy}
                      onClick={() => {
                        setPending({ id: member.id, kind: promote });
                      }}
                    >
                      {promoteLabel}
                    </button>
                    <button
                      type="button"
                      className="px-2 py-0.5 border border-line text-bad disabled:opacity-50"
                      disabled={busy}
                      onClick={() => {
                        setPending({ id: member.id, kind: "remove" });
                      }}
                    >
                      Remove
                    </button>
                  </>
                )}
                {manageable && confirming && (
                  <>
                    <button
                      type="button"
                      className="px-2 py-0.5 border border-line disabled:opacity-50"
                      disabled={busy}
                      onClick={() => {
                        void confirm(member, pending.kind);
                      }}
                    >
                      Confirm
                    </button>
                    <button
                      type="button"
                      className="px-2 py-0.5 border border-line"
                      onClick={() => {
                        setPending(null);
                      }}
                    >
                      Cancel
                    </button>
                  </>
                )}
              </span>
            </div>
          );
        })}
        {pendingInvitations.map((invitation) => (
          <div
            key={invitation.id}
            data-testid={`invitation-row-${invitation.id}`}
            className="flex justify-between items-center gap-4"
          >
            <span className="text-mut">
              {invitation.email} invited ({invitation.role === "admin" ? "admin" : "buyer"})
            </span>
            {canManage && (
              <span className="flex items-center gap-3">
                <button
                  type="button"
                  className="px-2 py-0.5 border border-line disabled:opacity-50"
                  disabled={busy}
                  onClick={() => {
                    void run(
                      () => actions.invite(invitation.email, invitation.role === "admin" ? "admin" : "member", true),
                      "The invitation could not be resent.",
                    );
                  }}
                >
                  Resend
                </button>
                <button
                  type="button"
                  className="px-2 py-0.5 border border-line text-bad disabled:opacity-50"
                  disabled={busy}
                  onClick={() => {
                    void run(() => actions.cancel(invitation.id), "The invitation could not be cancelled.");
                  }}
                >
                  Cancel
                </button>
              </span>
            )}
          </div>
        ))}
      </div>

      {canManage && (
        <form
          aria-label="Invite member"
          onSubmit={(event) => {
            void onInvite(event);
          }}
          className="flex flex-wrap items-end gap-3 border-t border-line pt-4"
        >
          <label className="flex flex-col gap-1">
            <span className="font-semibold">Email</span>
            <input
              type="email"
              required
              value={email}
              onChange={(event) => {
                setEmail(event.target.value);
              }}
              className="px-2 py-1 border border-line bg-bg text-fg"
            />
          </label>
          <label className="flex flex-col gap-1">
            <span className="font-semibold">Role</span>
            <select
              value={inviteRole}
              onChange={(event) => {
                setInviteRole(event.target.value as InviteRole);
              }}
              className="px-2 py-1 border border-line bg-bg text-fg"
            >
              <option value="member">Buyer</option>
              <option value="admin">Admin</option>
            </select>
          </label>
          <button type="submit" className="px-3 py-1 border border-line disabled:opacity-50" disabled={busy}>
            Invite
          </button>
        </form>
      )}

      {error && (
        <p role="alert" className="text-bad">
          {error}
        </p>
      )}
    </div>
  );
}
