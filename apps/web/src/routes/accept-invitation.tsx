import { useEffect, useRef, useState } from "react";
import { createFileRoute, Link, useNavigate } from "@tanstack/react-router";

import {
  authButtonClass,
  AuthError,
  authLinkClass,
  AuthPage,
} from "@/components/AuthPage";
import { authClient, authErrorMessage } from "@/lib/auth";

export const Route = createFileRoute("/accept-invitation")({
  validateSearch: (search) =>
    typeof search.id === "string" ? { id: search.id } : {},
  component: AcceptInvitation,
});

const INVALID_LINK = "This invitation link is not valid.";

export function AcceptInvitation() {
  const navigate = useNavigate();
  const { id } = Route.useSearch();
  const [error, setError] = useState<string | null>(
    id ? null : "This invitation link is missing an id.",
  );
  const [isSubmitting, setIsSubmitting] = useState(false);

  const buttonRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (id) {
      buttonRef.current?.focus();
    }
  }, [id]);

  async function accept(): Promise<void> {
    if (!id) return;
    setError(null);
    setIsSubmitting(true);
    try {
      const response = await authClient.organization.acceptInvitation({
        invitationId: id,
      });
      if (response.error) {
        if ("code" in response.error && response.error.code === "INVALID_ID") {
          setError(INVALID_LINK);
        } else {
          setError(
            authErrorMessage(response.error, "Unable to accept invitation"),
          );
        }
      } else {
        // Accepting writes the active organization to the session row but not to the
        // session cookie the auth service caches for 5 minutes; without this the app
        // shows "organization required" until that cache expires.
        await authClient.organization.setActive({
          organizationId: response.data.invitation.organizationId,
        });
        await navigate({ to: "/" });
      }
    } catch (acceptError) {
      setError(authErrorMessage(acceptError, "Unable to accept invitation"));
    } finally {
      setIsSubmitting(false);
    }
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
        <p className="text-xs text-mut">
          Accept this invitation to join the organization.
        </p>
        <AuthError message={error} />
        <button
          ref={buttonRef}
          type="button"
          autoFocus={Boolean(id)}
          disabled={isSubmitting || !id}
          onClick={() => void accept()}
          className={`${authButtonClass} disabled:cursor-not-allowed`}
        >
          {isSubmitting ? "Accepting..." : "Accept invitation"}
        </button>
      </div>
    </AuthPage>
  );
}
