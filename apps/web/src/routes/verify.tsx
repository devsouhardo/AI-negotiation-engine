import { useEffect, useRef, useState } from "react";
import { createFileRoute, Link, useNavigate } from "@tanstack/react-router";

import {
  authButtonClass,
  AuthError,
  AuthField,
  authLinkClass,
  AuthPage,
} from "@/components/AuthPage";
import {
  authClient,
  authError,
  type AuthFieldErrors,
  isUsedLinkError,
  setFieldError,
  USED_LINK_MESSAGE,
  validateEmail,
  VERIFY_CALLBACK_URL,
} from "@/lib/auth";
import { safeNext } from "@/lib/authRedirect";
import { invitationCallbackURL } from "@/lib/invitation";

export const Route = createFileRoute("/verify")({
  validateSearch: (
    search: Record<string, unknown>,
  ): {
    email?: string;
    invitation?: string;
    next?: string;
    error?: string;
    checked?: "verified";
  } => {
    const email = typeof search.email === "string" ? search.email : undefined;
    const next = safeNext(search.next);
    const result: {
      email?: string;
      invitation?: string;
      next?: string;
      error?: string;
      checked?: "verified";
    } = {};
    if (email !== undefined) result.email = email;
    if (typeof search.invitation === "string")
      result.invitation = search.invitation;
    if (next !== undefined) result.next = next;
    if (typeof search.error === "string") result.error = search.error;
    if (search.checked === "verified") result.checked = "verified";
    return result;
  },
  component: Verify,
});

export function Verify() {
  const navigate = useNavigate();
  const search = Route.useSearch();
  const session = authClient.useSession();
  const invitation = search.invitation;
  const next = search.next;

  useEffect(() => {
    if (!session.isPending && session.data !== null && !search.error) {
      void navigate({ to: "/", replace: true });
    }
  }, [session.isPending, session.data, search.error, navigate]);

  const isUsed = isUsedLinkError(search.error);
  const isOtherError = Boolean(search.error && !isUsed);
  const isAlreadyVerified = search.checked === "verified" && !search.error;

  const initialError = isUsed
    ? USED_LINK_MESSAGE
    : isOtherError
      ? "This verification link is not valid."
      : null;

  const [email, setEmail] = useState(search.email ?? "");
  const [fieldErrors, setFieldErrors] = useState<AuthFieldErrors>({});
  const [message, setMessage] = useState<string | null>(
    initialError ? null : "Check your email for a verification link.",
  );
  const [error, setError] = useState<string | null>(initialError);
  const [isSubmitting, setIsSubmitting] = useState(false);

  const emailRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    emailRef.current?.focus();
  }, []);

  async function resend(): Promise<void> {
    const emailError = validateEmail(email);
    if (emailError) {
      setFieldErrors({ email: emailError });
      emailRef.current?.focus();
      return;
    }

    setFieldErrors({});
    setError(null);
    setIsSubmitting(true);
    try {
      // An invited user lands on /accept-invitation after verifying; otherwise
      // verification links return through /verify (?checked=verified), which
      // forwards a now-signed-in user on to `next` when one was carried in.
      const callbackURL = invitation
        ? invitationCallbackURL(invitation)
        : next === undefined
          ? VERIFY_CALLBACK_URL
          : `${VERIFY_CALLBACK_URL}&next=${encodeURIComponent(next)}`;
      const response = await authClient.sendVerificationEmail({
        email,
        callbackURL,
      });
      if (response.error) {
        const err = authError(
          response.error,
          "Unable to resend verification email.",
        );
        if (err.field) {
          setFieldErrors({ [err.field]: err.message });
          emailRef.current?.focus();
        } else {
          setError(err.message);
        }
      } else {
        setMessage("A new verification link was sent.");
      }
    } catch (resendError) {
      const err = authError(
        resendError,
        "Unable to resend verification email.",
      );
      if (err.field) {
        setFieldErrors({ [err.field]: err.message });
        emailRef.current?.focus();
      } else {
        setError(err.message);
      }
    } finally {
      setIsSubmitting(false);
    }
  }

  return (
    <AuthPage
      title="Verify your email"
      footer={
        <Link
          className={authLinkClass}
          to="/sign-in"
          search={
            invitation
              ? { invitation }
              : next === undefined
                ? {}
                : { next }
          }
        >
          Return to sign in
        </Link>
      }
    >
      {isAlreadyVerified ? (
        <div className="grid gap-4">
          <p className="text-xs text-mut">
            Your email is verified. Sign in to continue.
          </p>
          <div>
            <Link className="text-xs text-fg underline" to="/sign-in">
              Sign in
            </Link>
          </div>
        </div>
      ) : (
        <div className="grid gap-4">
          {message ? <p className="text-xs text-mut">{message}</p> : null}
          <form
            className="grid gap-4"
            noValidate
            onSubmit={(event) => {
              event.preventDefault();
              void resend();
            }}
          >
            <AuthField
              label="Email"
              name="email"
              type="email"
              value={email}
              onChange={(val) => {
                setEmail(val);
                if (fieldErrors.email) {
                  setFieldErrors((prev) =>
                    setFieldError(prev, "email", validateEmail(val)),
                  );
                }
              }}
              autoComplete="email"
              autoFocus
              inputRef={emailRef}
              error={fieldErrors.email}
            />
            <AuthError message={error} />
            <button
              type="submit"
              disabled={isSubmitting}
              className={`${authButtonClass} disabled:cursor-wait`}
            >
              {isSubmitting
                ? "Sending..."
                : isUsed
                  ? "Send a new link"
                  : "Resend verification email"}
            </button>
          </form>
        </div>
      )}
    </AuthPage>
  );
}
