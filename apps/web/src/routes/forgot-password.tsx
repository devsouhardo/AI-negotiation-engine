import { useState } from "react";
import { createFileRoute, Link } from "@tanstack/react-router";

import { AuthError, AuthField, AuthPage } from "@/components/AuthPage";
import { authClient, authErrorMessage } from "@/lib/auth";

export const Route = createFileRoute("/forgot-password")({
  component: ForgotPassword,
});

export function ForgotPassword() {
  const [email, setEmail] = useState("");
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);

  async function submit(): Promise<void> {
    setMessage(null);
    setError(null);
    setIsSubmitting(true);
    try {
      const response = await authClient.requestPasswordReset({
        email,
        redirectTo: "/reset-password",
      });
      if (response.error) {
        setError(
          authErrorMessage(
            response.error,
            "Unable to request a password reset",
          ),
        );
      } else {
        setMessage(
          "If an account exists for that email, a reset link was sent.",
        );
      }
    } catch (submitError) {
      setError(
        authErrorMessage(submitError, "Unable to request a password reset"),
      );
    } finally {
      setIsSubmitting(false);
    }
  }

  return (
    <AuthPage
      title="Reset password"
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
          label="Email"
          name="email"
          type="email"
          value={email}
          onChange={setEmail}
          autoComplete="email"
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
          className="border border-fg px-3 py-2 text-xs text-fg hover:bg-fg hover:text-bg disabled:cursor-wait disabled:opacity-50"
        >
          {isSubmitting ? "Sending..." : "Send reset link"}
        </button>
      </form>
    </AuthPage>
  );
}
