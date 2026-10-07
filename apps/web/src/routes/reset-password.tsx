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
  USED_LINK_MESSAGE,
  validatePassword,
} from "@/lib/auth";

export const Route = createFileRoute("/reset-password")({
  validateSearch: (search: Record<string, unknown>) => ({
    ...(typeof search.token === "string" ? { token: search.token } : {}),
    ...(typeof search.error === "string" ? { error: search.error } : {}),
  }),
  component: ResetPassword,
});

export function ResetPassword() {
  const navigate = useNavigate();
  const search = Route.useSearch();
  const token = search.token;
  const initialLinkUsed = isUsedLinkError(search.error);
  const [linkUsed, setLinkUsed] = useState(initialLinkUsed);
  const [password, setPassword] = useState("");
  const [fieldErrors, setFieldErrors] = useState<AuthFieldErrors>({});
  const [error, setError] = useState<string | null>(
    initialLinkUsed
      ? USED_LINK_MESSAGE
      : token
        ? null
        : "This reset link is missing a token.",
  );
  const [isSubmitting, setIsSubmitting] = useState(false);

  const passwordRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (token) {
      passwordRef.current?.focus();
    }
  }, [token]);

  async function submit(): Promise<void> {
    if (!token || linkUsed) return;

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
        if (isUsedLinkError(authErrorCode(response.error))) {
          setLinkUsed(true);
          setError(USED_LINK_MESSAGE);
        } else {
          const err = authError(response.error, "Unable to reset password.");
          if (err.field) {
            setFieldErrors({ [err.field]: err.message });
            passwordRef.current?.focus();
          } else {
            setError(err.message);
          }
        }
      } else {
        await navigate({ to: "/sign-in", search: { reset: "done" } });
      }
    } catch (submitError) {
      if (isUsedLinkError(authErrorCode(submitError))) {
        setLinkUsed(true);
        setError(USED_LINK_MESSAGE);
      } else {
        const err = authError(submitError, "Unable to reset password.");
        if (err.field) {
          setFieldErrors({ [err.field]: err.message });
          passwordRef.current?.focus();
        } else {
          setError(err.message);
        }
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
        {linkUsed ? (
          <Link className="text-xs text-fg underline" to="/forgot-password">
            Send a new link
          </Link>
        ) : null}
        <button
          type="submit"
          disabled={isSubmitting || !token || linkUsed}
          className={`${authButtonClass} disabled:cursor-not-allowed`}
        >
          {isSubmitting ? "Saving..." : "Reset password"}
        </button>
      </form>
    </AuthPage>
  );
}
