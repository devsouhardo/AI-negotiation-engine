import { useState } from "react";
import { createFileRoute, Link, useNavigate } from "@tanstack/react-router";

import { AuthError, AuthField, AuthPage } from "@/components/AuthPage";
import { authClient, authErrorMessage } from "@/lib/auth";
import { safeNext } from "@/lib/authRedirect";

export const Route = createFileRoute("/sign-up")({
  validateSearch: (search: Record<string, unknown>): { next?: string } => {
    const next = safeNext(search.next);
    return next === undefined ? {} : { next };
  },
  component: SignUp,
});

export function SignUp() {
  const navigate = useNavigate();
  const { next } = Route.useSearch();
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);

  async function submit(): Promise<void> {
    setError(null);
    setIsSubmitting(true);
    try {
      const response = await authClient.signUp.email({
        name,
        email,
        password,
        callbackURL: next ?? "/",
      });
      if (response.error) {
        setError(authErrorMessage(response.error, "Unable to create account"));
        return;
      }
      await navigate({
        to: "/verify",
        search: next === undefined ? { email } : { email, next },
      });
    } catch (submitError) {
      setError(authErrorMessage(submitError, "Unable to create account"));
    } finally {
      setIsSubmitting(false);
    }
  }

  return (
    <AuthPage
      title="Create account"
      footer={
        <>
          <span>Already have an account? </span>
          <Link
            className="text-fg underline"
            to="/sign-in"
            search={next === undefined ? {} : { next }}
          >
            Sign in
          </Link>
        </>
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
          label="Name"
          name="name"
          value={name}
          onChange={setName}
          autoComplete="name"
        />
        <AuthField
          label="Email"
          name="email"
          type="email"
          value={email}
          onChange={setEmail}
          autoComplete="email"
        />
        <AuthField
          label="Password"
          name="password"
          type="password"
          value={password}
          onChange={setPassword}
          autoComplete="new-password"
        />
        <AuthError message={error} />
        <button
          type="submit"
          disabled={isSubmitting}
          className="border border-fg px-3 py-2 text-xs text-fg hover:bg-fg hover:text-bg disabled:cursor-wait disabled:opacity-50"
        >
          {isSubmitting ? "Creating account..." : "Create account"}
        </button>
      </form>
    </AuthPage>
  );
}
