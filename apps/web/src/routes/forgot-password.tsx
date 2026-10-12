import { useEffect, useRef, useState } from "react";
import { createFileRoute, Link } from "@tanstack/react-router";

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
  setFieldError,
  validateEmail,
} from "@/lib/auth";

export const Route = createFileRoute("/forgot-password")({
  component: ForgotPassword,
});

// The answer is the same whether or not an account exists for the address.
const SENT = "If an account exists for that email, a reset link was sent.";

export function ForgotPassword() {
  const [email, setEmail] = useState("");
  const [fieldErrors, setFieldErrors] = useState<AuthFieldErrors>({});
  const [sent, setSent] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);

  const emailRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    emailRef.current?.focus();
  }, []);

  function showFailure(failure: unknown): void {
    setSent(false);
    const err = authError(failure, "Unable to request a password reset.");
    if (err.field) {
      setFieldErrors({ [err.field]: err.message });
      emailRef.current?.focus();
    } else {
      setError(err.message);
    }
  }

  async function submit(): Promise<void> {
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
      const response = await authClient.requestPasswordReset({
        email,
        redirectTo: "/reset-password",
      });
      if (response.error) showFailure(response.error);
      else setSent(true);
    } catch (submitError) {
      showFailure(submitError);
    } finally {
      setIsSubmitting(false);
    }
  }

  return (
    <AuthPage
      title="Reset password"
      intro={sent ? undefined : "We email you a link to choose a new password."}
      footer={
        <Link className={authLinkClass} to="/sign-in">
          Back to sign in
        </Link>
      }
    >
      <form
        noValidate
        onSubmit={(event) => {
          event.preventDefault();
          void submit();
        }}
      >
        {sent ? <AuthMessage tone="ok">{SENT}</AuthMessage> : null}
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
        <AuthError message={error} />
        <button
          type="submit"
          disabled={isSubmitting}
          className={authButtonClass(sent ? "secondary" : "primary")}
        >
          {isSubmitting ? "Sending..." : sent ? "Send again" : "Send reset link"}
        </button>
      </form>
    </AuthPage>
  );
}
