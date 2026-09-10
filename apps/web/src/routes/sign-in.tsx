import { useState } from "react";
import { createFileRoute, Link, useNavigate } from "@tanstack/react-router";

import { AuthError, AuthField, AuthPage } from "@/components/AuthPage";
import { authClient, authErrorMessage } from "@/lib/auth";

export const Route = createFileRoute("/sign-in")({
  component: SignIn,
});

export function SignIn() {
  const navigate = useNavigate();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [step, setStep] = useState<"email" | "password">("email");
  const [error, setError] = useState<string | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);

  async function submit(): Promise<void> {
    if (step === "email") {
      setError(null);
      setStep("password");
      return;
    }

    setError(null);
    setIsSubmitting(true);
    try {
      const response = await authClient.signIn.email({
        email,
        password,
        callbackURL: "/",
      });
      if (response.error) {
        setError(
          authErrorMessage(response.error, "Incorrect email or password"),
        );
        return;
      }

      const session = await authClient.getSession();
      if (session.data) authClient.hydrateSession(session.data);
      await navigate({ to: "/" });
    } catch (submitError) {
      setError(authErrorMessage(submitError, "Incorrect email or password"));
    } finally {
      setIsSubmitting(false);
    }
  }

  return (
    <AuthPage
      title="Sign in"
      footer={
        <>
          <Link className="text-fg underline" to="/sign-up">
            Create an account
          </Link>
          <span className="px-2">·</span>
          <Link className="text-fg underline" to="/forgot-password">
            Forgot password?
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
          label="Email or identifier"
          name="email"
          type="email"
          value={email}
          onChange={setEmail}
          autoComplete="username"
        />
        {step === "password" ? (
          <AuthField
            label="Password"
            name="password"
            type="password"
            value={password}
            onChange={setPassword}
            autoComplete="current-password"
          />
        ) : null}
        <AuthError message={error} />
        <div className="flex items-center gap-3">
          {step === "password" ? (
            <button
              type="button"
              className="text-xs text-mut underline"
              onClick={() => {
                setStep("email");
              }}
            >
              Back
            </button>
          ) : null}
          <button
            type="submit"
            disabled={isSubmitting}
            className="border border-fg px-3 py-2 text-xs text-fg hover:bg-fg hover:text-bg disabled:cursor-wait disabled:opacity-50"
          >
            {isSubmitting
              ? "Signing in..."
              : step === "email"
                ? "Continue"
                : "Sign in"}
          </button>
        </div>
      </form>
    </AuthPage>
  );
}
