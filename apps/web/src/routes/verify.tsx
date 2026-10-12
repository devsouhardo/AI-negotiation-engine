import { useEffect, useRef, useState } from "react";
import { createFileRoute, Link, useNavigate } from "@tanstack/react-router";

import {
  authButtonClass,
  AuthError,
  AuthField,
  authLinkClass,
  AuthMessage,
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

type VerifySearch = {
  email?: string;
  invitation?: string;
  next?: string;
  error?: string;
  checked?: "verified";
};

export const Route = createFileRoute("/verify")({
  validateSearch: (search: Record<string, unknown>): VerifySearch => {
    const next = safeNext(search.next);
    const result: VerifySearch = {};
    if (typeof search.email === "string") result.email = search.email;
    if (typeof search.invitation === "string") result.invitation = search.invitation;
    if (next !== undefined) result.next = next;
    if (typeof search.error === "string") result.error = search.error;
    if (search.checked === "verified") result.checked = "verified";
    return result;
  },
  component: Verify,
});

// Three states: a link was sent (after sign-up), the followed link failed (ask for a new one),
// and done. A followed link that signed the user in moves straight on.
export function Verify() {
  const navigate = useNavigate();
  const search = Route.useSearch();
  const session = authClient.useSession();
  const { invitation, next } = search;
  const carried = invitation ? { invitation } : next === undefined ? {} : { next };

  useEffect(() => {
    if (!session.isPending && session.data !== null && !search.error) {
      void navigate({ href: next ?? "/", replace: true });
    }
  }, [session.isPending, session.data, search.error, next, navigate]);

  const linkFailed = search.error
    ? isUsedLinkError(search.error)
      ? USED_LINK_MESSAGE
      : "This verification link is not valid."
    : null;
  // Without the address (a visit by hand) the page asks for it, as after a failed link.
  const asksForEmail = linkFailed !== null || search.email === undefined;

  const [email, setEmail] = useState(search.email ?? "");
  const [fieldErrors, setFieldErrors] = useState<AuthFieldErrors>({});
  const [resent, setResent] = useState(false);
  const [error, setError] = useState<string | null>(linkFailed);
  const [isSubmitting, setIsSubmitting] = useState(false);

  const emailRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    emailRef.current?.focus();
  }, []);

  function showFailure(failure: unknown): void {
    const err = authError(failure, "Unable to resend verification email.");
    if (err.field) {
      setFieldErrors({ [err.field]: err.message });
      emailRef.current?.focus();
    } else {
      setError(err.message);
    }
  }

  async function resend(): Promise<void> {
    const emailError = validateEmail(email);
    if (emailError) {
      setFieldErrors({ email: emailError });
      emailRef.current?.focus();
      return;
    }

    setFieldErrors({});
    setError(null);
    setResent(false);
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
      const response = await authClient.sendVerificationEmail({ email, callbackURL });
      if (response.error) showFailure(response.error);
      else setResent(true);
    } catch (resendError) {
      showFailure(resendError);
    } finally {
      setIsSubmitting(false);
    }
  }

  const footer = (
    <Link className={authLinkClass} to="/sign-in" search={carried}>
      Return to sign in
    </Link>
  );

  if (search.checked === "verified" && !search.error) {
    return (
      <AuthPage title="Email verified" intro="Your email is verified. Sign in to continue.">
        <Link className={authButtonClass()} to="/sign-in" search={carried}>
          Sign in
        </Link>
      </AuthPage>
    );
  }

  return (
    <AuthPage
      title="Verify your email"
      intro={
        asksForEmail ? undefined : (
          <>
            We sent a link to <span className="text-fg">{search.email}</span>. Open it to finish.
          </>
        )
      }
      footer={footer}
    >
      <form
        noValidate
        onSubmit={(event) => {
          event.preventDefault();
          void resend();
        }}
      >
        <AuthError message={error} />
        {resent ? <AuthMessage tone="ok">A new verification link was sent.</AuthMessage> : null}
        {asksForEmail ? (
          <AuthField
            label="Email"
            name="email"
            type="email"
            value={email}
            onChange={(val) => {
              setEmail(val);
              if (fieldErrors.email) {
                setFieldErrors((prev) => setFieldError(prev, "email", validateEmail(val)));
              }
            }}
            autoComplete="email"
            autoFocus
            inputRef={emailRef}
            error={fieldErrors.email}
            locked={isSubmitting}
          />
        ) : null}
        <button
          type="submit"
          disabled={isSubmitting}
          className={authButtonClass(asksForEmail ? "primary" : "secondary")}
        >
          {isSubmitting
            ? "Sending..."
            : asksForEmail
              ? "Send a new link"
              : "Resend verification email"}
        </button>
      </form>
    </AuthPage>
  );
}
