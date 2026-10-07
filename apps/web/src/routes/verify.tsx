import { useEffect, useRef, useState } from "react";
import { createFileRoute, Link } from "@tanstack/react-router";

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
  setFieldError,
  validateEmail,
} from "@/lib/auth";
import { safeNext } from "@/lib/authRedirect";
import { invitationCallbackURL } from "@/lib/invitation";

export const Route = createFileRoute("/verify")({
  validateSearch: (
    search: Record<string, unknown>,
  ): { email?: string; invitation?: string; next?: string } => {
    const email = typeof search.email === "string" ? search.email : undefined;
    const next = safeNext(search.next);
    const result: { email?: string; invitation?: string; next?: string } = {};
    if (email !== undefined) result.email = email;
    if (typeof search.invitation === "string")
      result.invitation = search.invitation;
    if (next !== undefined) result.next = next;
    return result;
  },
  component: Verify,
});

export function Verify() {
  const search = Route.useSearch();
  const [email, setEmail] = useState(search.email ?? "");
  const invitation = search.invitation;
  const next = search.next;
  const [fieldErrors, setFieldErrors] = useState<AuthFieldErrors>({});
  const [message, setMessage] = useState(
    "Check your email for a verification link.",
  );
  const [error, setError] = useState<string | null>(null);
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
      const callbackURL = invitation
        ? invitationCallbackURL(invitation)
        : (next ?? "/");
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
      <div className="grid gap-4">
        <p className="text-xs text-mut">{message}</p>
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
            {isSubmitting ? "Sending..." : "Resend verification email"}
          </button>
        </form>
      </div>
    </AuthPage>
  );
}
