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

export const Route = createFileRoute("/forgot-password")({
  component: ForgotPassword,
});

export function ForgotPassword() {
  const [email, setEmail] = useState("");
  const [fieldErrors, setFieldErrors] = useState<AuthFieldErrors>({});
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);

  const emailRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    emailRef.current?.focus();
  }, []);

  async function submit(): Promise<void> {
    const emailError = validateEmail(email);
    if (emailError) {
      setFieldErrors({ email: emailError });
      emailRef.current?.focus();
      return;
    }

    setFieldErrors({});
    setMessage(null);
    setError(null);
    setIsSubmitting(true);
    try {
      const response = await authClient.requestPasswordReset({
        email,
        redirectTo: "/reset-password",
      });
      if (response.error) {
        const err = authError(
          response.error,
          "Unable to request a password reset.",
        );
        if (err.field) {
          setFieldErrors({ [err.field]: err.message });
          emailRef.current?.focus();
        } else {
          setError(err.message);
        }
      } else {
        setMessage(
          "If an account exists for that email, a reset link was sent.",
        );
      }
    } catch (submitError) {
      const err = authError(
        submitError,
        "Unable to request a password reset.",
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
      title="Reset password"
      footer={
        <Link className={authLinkClass} to="/sign-in">
          Return to sign in
        </Link>
      }
    >
      <form
        className="grid gap-4"
        noValidate
        onSubmit={(event) => {
          event.preventDefault();
          void submit();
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
        {message ? (
          <p role="status" className="text-xs text-ok">
            {message}
          </p>
        ) : null}
        <AuthError message={error} />
        <button
          type="submit"
          disabled={isSubmitting}
          className={`${authButtonClass} disabled:cursor-wait`}
        >
          {isSubmitting ? "Sending..." : "Send reset link"}
        </button>
      </form>
    </AuthPage>
  );
}
