import { useEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { createFileRoute, Link, useNavigate } from "@tanstack/react-router";

import {
  authButtonClass,
  AuthError,
  authLinkClass,
  AuthPage,
} from "@/components/AuthPage";
import { SignOutButton } from "@/components/SignOutButton";
import { Skeleton } from "@/components/ui/states";
import { authClient, authErrorCode } from "@/lib/auth";
import {
  acceptAndActivate,
  invitationPreviewQuery,
  invitedAs,
} from "@/lib/invitation";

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

const NO_LONGER_VALID =
  "This invitation is no longer valid. Ask the person who invited you to send a new one.";

/** Two muted lines holding the place of the invitation's sentence while it loads. */
function IntroSkeleton() {
  return (
    <div role="status" aria-label="Loading the invitation" className="mb-3.5 grid gap-2">
      <Skeleton className="h-2.5 w-full" />
      <Skeleton className="h-2.5 w-2/3" />
    </div>
  );
}

export function AcceptInvitation() {
  const { id } = Route.useSearch();
  const session = authClient.useSession();

  if (!id) {
    return (
      <AuthPage title="Accept invitation">
        <AuthError message="This invitation link is missing an id." />
      </AuthPage>
    );
  }
  if (session.isPending) {
    return (
      <AuthPage title="Accept invitation">
        <IntroSkeleton />
      </AuthPage>
    );
  }
  if (session.data === null) return <SignedOutInvitation id={id} />;
  return <SignedInInvitation id={id} email={session.data.user.email} />;
}

// Signed out: the public preview names the organization; without it the page still offers both ways in.
function SignedOutInvitation({ id }: { id: string }) {
  const preview = useQuery(invitationPreviewQuery(id));

  if (preview.data === null) {
    return (
      <AuthPage
        title="Accept invitation"
        footer={
          <Link className={authLinkClass} to="/sign-in">
            Sign in
          </Link>
        }
      >
        <AuthError message={NO_LONGER_VALID} />
      </AuthPage>
    );
  }

  const invitation = preview.data;
  return (
    <AuthPage
      title={invitation ? `Join ${invitation.organizationName}` : "Accept invitation"}
      intro={
        preview.isPending ? undefined : invitation ? (
          `${invitation.inviterEmail} invited you as ${invitedAs(invitation.role).role}. Sign in or create an account with the address the invitation was sent to.`
        ) : (
          "You have been invited to an organization on APRON. Sign in or create an account with the email address the invitation was sent to."
        )
      }
    >
      {preview.isPending ? <IntroSkeleton /> : null}
      <div className="grid gap-2">
        <Link to="/sign-in" search={{ invitation: id }} className={authButtonClass()}>
          Sign in
        </Link>
        <Link to="/sign-up" search={{ invitation: id }} className={authButtonClass("secondary")}>
          Create account
        </Link>
      </div>
    </AuthPage>
  );
}

function SignedInInvitation({ id, email }: { id: string; email: string }) {
  const navigate = useNavigate();
  const { accept } = Route.useSearch();
  const [actionError, setActionError] = useState<string | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const autoAcceptRan = useRef(false);
  const buttonRef = useRef<HTMLButtonElement>(null);

  const invitationQuery = useQuery({
    queryKey: ["invitation", id],
    queryFn: async () => {
      const response = await authClient.organization.getInvitation({ query: { id } });
      if (response.error) {
        throw Object.assign(
          new Error(response.error.message ?? "Unable to load invitation"),
          { code: response.error.code },
        );
      }
      return response.data;
    },
    retry: false,
  });
  const invitation = invitationQuery.data;

  useEffect(() => {
    if (invitation) buttonRef.current?.focus();
  }, [invitation]);

  // Arriving from sign-in or a verification link (?accept=true) accepts once, without a click.
  useEffect(() => {
    if (!accept || !invitation || autoAcceptRan.current) return;
    autoAcceptRan.current = true;
    setIsSubmitting(true);
    void acceptAndActivate(id).then((errMsg) => {
      setIsSubmitting(false);
      if (errMsg) setActionError(errMsg);
      else void navigate({ to: "/" });
    });
  }, [accept, id, invitation, navigate]);

  async function handleAccept(): Promise<void> {
    setActionError(null);
    setIsSubmitting(true);
    const errMsg = await acceptAndActivate(id);
    setIsSubmitting(false);
    if (errMsg) setActionError(errMsg);
    else await navigate({ to: "/" });
  }

  if (invitationQuery.isPending) {
    return (
      <AuthPage title="Accept invitation">
        <IntroSkeleton />
      </AuthPage>
    );
  }

  if (invitationQuery.isError) {
    if (authErrorCode(invitationQuery.error) === "YOU_ARE_NOT_THE_RECIPIENT_OF_THE_INVITATION") {
      return (
        <AuthPage title="Accept invitation">
          <AuthError
            message={`This invitation is for a different email address. You are signed in as ${email}.`}
          />
          <SignOutButton className={authButtonClass("secondary")} invitation={id}>
            Sign out and switch
          </SignOutButton>
        </AuthPage>
      );
    }
    return (
      <AuthPage title="Accept invitation">
        <AuthError message={NO_LONGER_VALID} />
        <SignOutButton className={authButtonClass("secondary")} />
      </AuthPage>
    );
  }

  const { organizationName, inviterEmail } = invitationQuery.data;
  const role = invitedAs(invitationQuery.data.role);
  return (
    <AuthPage
      title={`Join ${organizationName}`}
      intro={`${inviterEmail} invited you as ${role.role}. ${role.may}`.trim()}
    >
      <AuthError message={actionError} />
      <button
        ref={buttonRef}
        type="button"
        autoFocus
        disabled={isSubmitting}
        onClick={() => void handleAccept()}
        className={authButtonClass()}
      >
        {isSubmitting ? "Accepting..." : "Accept invitation"}
      </button>
    </AuthPage>
  );
}
