import { useEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { createFileRoute, Link, useNavigate } from "@tanstack/react-router";

import {
  authButtonClass,
  AuthError,
  authLinkClass,
  AuthPage,
} from "@/components/AuthPage";
import { authClient } from "@/lib/auth";
import { acceptAndActivate } from "@/lib/invitation";

export const Route = createFileRoute("/accept-invitation")({
  validateSearch: (
    search: Record<string, unknown>,
  ): { id?: string; accept?: boolean } => {
    const result: { id?: string; accept?: boolean } = {};
    if (typeof search.id === "string") result.id = search.id;
    if (search.accept === true || search.accept === "true") result.accept = true;
    return result;
  },
  component: AcceptInvitation,
});

function roleLabel(role: string): string {
  if (role === "admin" || role === "owner") return "admin";
  if (role === "member") return "buyer";
  return role;
}

export function AcceptInvitation() {
  const navigate = useNavigate();
  const { id, accept } = Route.useSearch();
  const session = authClient.useSession();
  const [actionError, setActionError] = useState<string | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const autoAcceptRan = useRef(false);

  const buttonRef = useRef<HTMLButtonElement>(null);

  const invitationQuery = useQuery({
    queryKey: ["invitation", id],
    queryFn: async () => {
      if (!id) throw new Error("Missing invitation id");
      const response = await authClient.organization.getInvitation({
        query: { id },
      });
      if (response.error) {
        throw Object.assign(
          new Error(response.error.message ?? "Unable to load invitation"),
          { code: response.error.code },
        );
      }
      return response.data;
    },
    enabled: Boolean(id && session.data),
    retry: false,
  });

  const invitation = invitationQuery.data;

  useEffect(() => {
    if (id && invitation) {
      buttonRef.current?.focus();
    }
  }, [id, invitation]);

  useEffect(() => {
    if (!accept || !id || !invitation || autoAcceptRan.current) return;
    autoAcceptRan.current = true;
    setIsSubmitting(true);
    void acceptAndActivate(id).then((errMsg) => {
      setIsSubmitting(false);
      if (errMsg) {
        setActionError(errMsg);
      } else {
        void navigate({ to: "/" });
      }
    });
  }, [accept, id, invitation, navigate]);

  async function handleAccept(): Promise<void> {
    if (!id) return;
    setActionError(null);
    setIsSubmitting(true);
    const errMsg = await acceptAndActivate(id);
    setIsSubmitting(false);
    if (errMsg) {
      setActionError(errMsg);
    } else {
      await navigate({ to: "/" });
    }
  }

  if (!id) {
    return (
      <AuthPage title="Accept invitation">
        <div className="grid gap-4">
          <AuthError message="This invitation link is missing an id." />
        </div>
      </AuthPage>
    );
  }

  if (session.isPending) {
    return (
      <AuthPage title="Accept invitation">
        <div role="status" className="text-xs text-mut">
          Loading
        </div>
      </AuthPage>
    );
  }

  if (session.data === null) {
    return (
      <AuthPage title="Accept invitation">
        <div className="grid gap-4">
          <p className="text-xs text-mut">
            You have been invited to an organization on APRON. Sign in or create an account with the email address the invitation was sent to.
          </p>
          <div className="flex items-center gap-3">
            <Link
              to="/sign-in"
              search={{ invitation: id }}
              className="border border-fg px-3 py-2 text-xs text-fg hover:bg-fg hover:text-bg"
            >
              Sign in
            </Link>
            <Link
              to="/sign-up"
              search={{ invitation: id }}
              className="border border-fg px-3 py-2 text-xs text-fg hover:bg-fg hover:text-bg"
            >
              Create account
            </Link>
          </div>
        </div>
      </AuthPage>
    );
  }

  if (invitationQuery.isPending) {
    return (
      <AuthPage title="Accept invitation">
        <div role="status" className="text-xs text-mut">
          Loading
        </div>
      </AuthPage>
    );
  }

  if (invitationQuery.isError) {
    const error = invitationQuery.error as
      | { code?: string; message?: string }
      | undefined;
    const isNotRecipient =
      error?.code === "YOU_ARE_NOT_THE_RECIPIENT_OF_THE_INVITATION";
    const errorMessage = isNotRecipient
      ? "This invitation is for a different email address."
      : "This invitation is no longer valid.";

    return (
      <AuthPage title="Accept invitation">
        <div className="grid gap-4">
          <AuthError message={errorMessage} />
          <button
            type="button"
            onClick={() => void authClient.signOut()}
            className="w-fit border border-fg px-3 py-2 text-xs text-fg hover:bg-fg hover:text-bg"
          >
            Sign out
          </button>
        </div>
      </AuthPage>
    );
  }

  return (
    <AuthPage
      title="Accept invitation"
      footer={
        <Link className={authLinkClass} to="/sign-in">
          Sign in first
        </Link>
      }
    >
      <div className="grid gap-4">
        {invitation ? (
          <p className="text-xs text-mut">
            {invitation.inviterEmail} invited you to join {invitation.organizationName} as {roleLabel(invitation.role)}.
          </p>
        ) : null}
        <AuthError message={actionError} />
        <button
          ref={buttonRef}
          type="button"
          autoFocus={Boolean(id)}
          disabled={isSubmitting || !id}
          onClick={() => void handleAccept()}
          className={`${authButtonClass} disabled:cursor-not-allowed`}
        >
          {isSubmitting ? "Accepting..." : "Accept invitation"}
        </button>
      </div>
    </AuthPage>
  );
}
