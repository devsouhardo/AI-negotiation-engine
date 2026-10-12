import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";
import { useState, type ReactElement } from "react";

import { authButtonClass, AuthError, AuthPage } from "@/components/AuthPage";
import { SignOutButton } from "@/components/SignOutButton";
import { buttonClass } from "@/components/ui/button";
import { ErrorState, Skeleton } from "@/components/ui/states";
import { authClient } from "@/lib/auth";
import { acceptAndActivate, roleLabel } from "@/lib/invitation";
import { failureReason } from "@/lib/staleNote";

/**
 * A signed-in person in no organization: accept a waiting invitation (amber, the action they need)
 * or create their own organization. The gate in routes/__root.tsx decides when this shows.
 */
export function NoOrganization(): ReactElement {
  const navigate = useNavigate();
  const [error, setError] = useState<string | null>(null);
  const [acceptingId, setAcceptingId] = useState<string | null>(null);

  const invitationsQuery = useQuery({
    queryKey: ["user-invitations"],
    queryFn: async () => {
      const response = await authClient.organization.listUserInvitations();
      if (response.error) {
        throw new Error(response.error.message ?? "Unable to load invitations");
      }
      return response.data;
    },
    retry: false,
  });

  const now = new Date();
  const waiting = (invitationsQuery.data ?? []).filter(
    (inv) => new Date(inv.expiresAt) > now,
  );

  async function handleAccept(invitationId: string): Promise<void> {
    setError(null);
    setAcceptingId(invitationId);
    try {
      const errMsg = await acceptAndActivate(invitationId);
      if (errMsg) setError(errMsg);
      else await navigate({ to: "/" });
    } finally {
      setAcceptingId(null);
    }
  }

  return (
    <div data-testid="not-provisioned">
      <AuthPage
        title="You are not in an organization"
        intro={
          waiting.length > 0 || invitationsQuery.isPending
            ? "Accept an invitation, or create your own organization."
            : "Ask a colleague to invite you, or create your own organization."
        }
        footer={<SignOutButton />}
      >
        <AuthError message={error} />
        {invitationsQuery.isPending ? (
          <div role="status" aria-label="Loading invitations" className="mb-3.5">
            <Skeleton className="h-[54px] w-full rounded-lg" />
          </div>
        ) : null}
        {invitationsQuery.isError ? (
          <div className="mb-3.5">
            <ErrorState
              message={`Couldn't load your invitations: ${failureReason(invitationsQuery.error)}.`}
              onRetry={() => void invitationsQuery.refetch()}
            />
          </div>
        ) : null}
        {waiting.length > 0 ? (
          <ul data-testid="pending-invitations" className="mb-3.5 grid gap-2">
            {waiting.map((inv) => (
              <li
                key={inv.id}
                className="flex items-center justify-between gap-2 rounded-lg border border-line px-[11px] py-2"
              >
                <div className="min-w-0">
                  <div className="truncate">{inv.organizationName}</div>
                  <div className="text-xs text-mut">{roleLabel(inv.role)}</div>
                </div>
                <button
                  type="button"
                  aria-label={`Accept invitation to ${inv.organizationName}`}
                  disabled={acceptingId !== null}
                  onClick={() => void handleAccept(inv.id)}
                  className={buttonClass("need", "sm")}
                >
                  {acceptingId === inv.id ? "Accepting..." : "Accept"}
                </button>
              </li>
            ))}
          </ul>
        ) : null}
        <Link
          to="/create-organization"
          className={authButtonClass(waiting.length > 0 || invitationsQuery.isPending ? "secondary" : "primary")}
        >
          Create organization
        </Link>
      </AuthPage>
    </div>
  );
}
