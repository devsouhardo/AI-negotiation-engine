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
  MIN_PASSWORD_LENGTH,
  setFieldError,
  validatePassword,
} from "@/lib/auth";

export const Route = createFileRoute("/reset-password")({
  validateSearch: (search) =>
    typeof search.token === "string" ? { token: search.token } : {},
  component: ResetPassword,
});

export function ResetPassword() {
  const navigate = useNavigate();
  const { token } = Route.useSearch();
  const [password, setPassword] = useState("");
  const [fieldErrors, setFieldErrors] = useState<AuthFieldErrors>({});
  const [error, setError] = useState<string | null>(
    token ? null : "This reset link is missing a token.",
  );
  const [isSubmitting, setIsSubmitting] = useState(false);

  const passwordRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (token) {
      passwordRef.current?.focus();
    }
  }, [token]);

  async function submit(): Promise<void> {
    if (!token) return;

    const passwordError = validatePassword(password, { isNew: true });
    if (passwordError) {
      setFieldErrors({ password: passwordError });
      passwordRef.current?.focus();
      return;
    }

    setFieldErrors({});
    setError(null);
    setIsSubmitting(true);
    try {
      const response = await authClient.resetPassword({
        newPassword: password,
        token,
      });
      if (response.error) {
        const err = authError(response.error, "Unable to reset password.");
        if (err.field) {
          setFieldErrors({ [err.field]: err.message });
          passwordRef.current?.focus();
        } else {
          setError(err.message);
        }
      } else {
        await navigate({ to: "/sign-in" });
      }
    } catch (submitError) {
      const err = authError(submitError, "Unable to reset password.");
      if (err.field) {
        setFieldErrors({ [err.field]: err.message });
        passwordRef.current?.focus();
      } else {
        setError(err.message);
      }
    } finally {
      setIsSubmitting(false);
    }
  }

  return (
    <AuthPage
      title="Choose a new password"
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
          label="New password"
          name="password"
          type="password"
          value={password}
          onChange={(val) => {
            setPassword(val);
            if (fieldErrors.password) {
              setFieldErrors((prev) =>
                setFieldError(
                  prev,
                  "password",
                  validatePassword(val, { isNew: true }),
                ),
              );
            }
          }}
          autoComplete="new-password"
          hint={`At least ${String(MIN_PASSWORD_LENGTH)} characters.`}
          autoFocus={Boolean(token)}
          inputRef={passwordRef}
          error={fieldErrors.password}
        />
        <AuthError message={error} />
        <button
          type="submit"
          disabled={isSubmitting || !token}
          className={`${authButtonClass} disabled:cursor-not-allowed`}
        >
          {isSubmitting ? "Saving..." : "Reset password"}
        </button>
      </form>
    </AuthPage>
  );
}
