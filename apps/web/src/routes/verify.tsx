import { useState } from "react";
import { createFileRoute, Link } from "@tanstack/react-router";

import { AuthError, AuthField, AuthPage } from "@/components/AuthPage";
import { authClient, authErrorMessage } from "@/lib/auth";
import { safeNext } from "@/lib/authRedirect";

export const Route = createFileRoute("/verify")({
  validateSearch: (
    search: Record<string, unknown>,
  ): { email?: string; next?: string } => {
    const email = typeof search.email === "string" ? search.email : undefined;
    const next = safeNext(search.next);
    const result: { email?: string; next?: string } = {};
    if (email !== undefined) result.email = email;
    if (next !== undefined) result.next = next;
    return result;
  },
  component: Verify,
});

export function Verify() {
  const search = Route.useSearch();
  const [email, setEmail] = useState(search.email ?? "");
  const next = search.next;
  const [message, setMessage] = useState(
    "Check your email for a verification link.",
  );
  const [error, setError] = useState<string | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);

  async function resend(): Promise<void> {
    setError(null);
    setIsSubmitting(true);
    try {
      const response = await authClient.sendVerificationEmail({
        email,
        callbackURL: next ?? "/",
      });
      if (response.error) {
        setError(
          authErrorMessage(
            response.error,
            "Unable to resend verification email",
          ),
        );
      } else {
        setMessage("A new verification link was sent.");
      }
    } catch (resendError) {
      setError(
        authErrorMessage(resendError, "Unable to resend verification email"),
      );
    } finally {
      setIsSubmitting(false);
    }
  }

  return (
    <AuthPage
      title="Verify your email"
      footer={
        <Link
          className="text-fg underline"
          to="/sign-in"
          search={next === undefined ? {} : { next }}
        >
          Return to sign in
        </Link>
      }
    >
      <div className="grid gap-4">
        <p className="text-xs text-mut">{message}</p>
        <form
          className="grid gap-4"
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
            onChange={setEmail}
            autoComplete="email"
          />
          <AuthError message={error} />
          <button
            type="submit"
            disabled={isSubmitting}
            className="border border-fg px-3 py-2 text-xs text-fg hover:bg-fg hover:text-bg disabled:cursor-wait disabled:opacity-50"
          >
            {isSubmitting ? "Sending..." : "Resend verification email"}
          </button>
        </form>
      </div>
    </AuthPage>
  );
}
