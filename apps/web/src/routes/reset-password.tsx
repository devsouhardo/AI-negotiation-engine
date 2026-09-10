import { useState } from "react";
import { createFileRoute, Link, useNavigate } from "@tanstack/react-router";

import { AuthError, AuthField, AuthPage } from "@/components/AuthPage";
import { authClient, authErrorMessage } from "@/lib/auth";

export const Route = createFileRoute("/reset-password")({
  validateSearch: (search) =>
    typeof search.token === "string" ? { token: search.token } : {},
  component: ResetPassword,
});

export function ResetPassword() {
  const navigate = useNavigate();
  const { token } = Route.useSearch();
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(
    token ? null : "This reset link is missing a token.",
  );
  const [isSubmitting, setIsSubmitting] = useState(false);

  async function submit(): Promise<void> {
    if (!token) return;
    setError(null);
    setIsSubmitting(true);
    try {
      const response = await authClient.resetPassword({
        newPassword: password,
        token,
      });
      if (response.error) {
        setError(authErrorMessage(response.error, "Unable to reset password"));
      } else {
        await navigate({ to: "/sign-in" });
      }
    } catch (submitError) {
      setError(authErrorMessage(submitError, "Unable to reset password"));
    } finally {
      setIsSubmitting(false);
    }
  }

  return (
    <AuthPage
      title="Choose a new password"
      footer={
        <Link className="text-fg underline" to="/sign-in">
          Return to sign in
        </Link>
      }
    >
      <form
        className="grid gap-4"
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
          onChange={setPassword}
          autoComplete="new-password"
        />
        <AuthError message={error} />
        <button
          type="submit"
          disabled={isSubmitting || !token}
          className="border border-fg px-3 py-2 text-xs text-fg hover:bg-fg hover:text-bg disabled:cursor-not-allowed disabled:opacity-50"
        >
          {isSubmitting ? "Saving..." : "Reset password"}
        </button>
      </form>
    </AuthPage>
  );
}
