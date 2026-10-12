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
  authErrorCode,
  type AuthFieldErrors,
  isUsedLinkError,
  MIN_PASSWORD_LENGTH,
  setFieldError,
  validatePassword,
} from "@/lib/auth";

export const Route = createFileRoute("/reset-password")({
  validateSearch: (search: Record<string, unknown>) => ({
    ...(typeof search.token === "string" ? { token: search.token } : {}),
    ...(typeof search.error === "string" ? { error: search.error } : {}),
  }),
  component: ResetPassword,
});

const EXPIRED_LINK = "This reset link is invalid or has expired. Request a new one.";
const MISSING_TOKEN = "This reset link is missing a token. Request a new one.";

export function ResetPassword() {
  const navigate = useNavigate();
  const search = Route.useSearch();
  const token = search.token;
  // A used, expired or tampered link, or one without a token: the only way on is a new link.
  const [deadLink, setDeadLink] = useState<string | null>(
    isUsedLinkError(search.error) ? EXPIRED_LINK : token ? null : MISSING_TOKEN,
  );
  const [password, setPassword] = useState("");
  const [fieldErrors, setFieldErrors] = useState<AuthFieldErrors>({});
  const [error, setError] = useState<string | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);

  const passwordRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    passwordRef.current?.focus();
  }, []);

  function showFailure(failure: unknown): void {
    if (isUsedLinkError(authErrorCode(failure))) {
      setDeadLink(EXPIRED_LINK);
      return;
    }
    const err = authError(failure, "Unable to reset password.");
    if (err.field) {
      setFieldErrors({ [err.field]: err.message });
      passwordRef.current?.focus();
    } else {
      setError(err.message);
    }
  }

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
      const response = await authClient.resetPassword({ newPassword: password, token });
      if (response.error) showFailure(response.error);
      else await navigate({ to: "/sign-in", search: { reset: "done" } });
    } catch (submitError) {
      showFailure(submitError);
    } finally {
      setIsSubmitting(false);
    }
  }

  const footer = (
    <Link className={authLinkClass} to="/sign-in">
      Back to sign in
    </Link>
  );

  if (deadLink) {
    return (
      <AuthPage title="Choose a new password" footer={footer}>
        <AuthError message={deadLink} />
        <Link className={authButtonClass()} to="/forgot-password">
          Request a new link
        </Link>
      </AuthPage>
    );
  }

  return (
    <AuthPage title="Choose a new password" footer={footer}>
      <form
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
                setFieldError(prev, "password", validatePassword(val, { isNew: true })),
              );
            }
          }}
          autoComplete="new-password"
          hint={`At least ${String(MIN_PASSWORD_LENGTH)} characters.`}
          autoFocus
          inputRef={passwordRef}
          error={fieldErrors.password}
          locked={isSubmitting}
        />
        <AuthError message={error} />
        <button type="submit" disabled={isSubmitting} className={authButtonClass()}>
          {isSubmitting ? "Saving..." : "Reset password"}
        </button>
      </form>
    </AuthPage>
  );
}
