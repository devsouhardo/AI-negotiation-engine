import { useRef, useState } from "react";
import { createFileRoute, Link, useNavigate } from "@tanstack/react-router";

import { AuthError, AuthField, AuthPage } from "@/components/AuthPage";
import { authClient, authErrorMessage, rateLimitMessage } from "@/lib/auth";
import { safeNext } from "@/lib/authRedirect";

export const Route = createFileRoute("/sign-in")({
  validateSearch: (search: Record<string, unknown>): { next?: string } => {
    const next = safeNext(search.next);
    return next === undefined ? {} : { next };
  },
  component: SignIn,
});

export const EMAIL_INVALID = "Enter a valid email address";

export function SignIn() {
  const navigate = useNavigate();
  const { next } = Route.useSearch();
  const target = next ?? "/";
  const emailRef = useRef<HTMLInputElement>(null);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [step, setStep] = useState<"email" | "password">("email");
  const [error, setError] = useState<string | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);

  async function submit(): Promise<void> {
    const input = emailRef.current;
    if (input && !input.validity.valid) {
      setStep("email");
      setError(EMAIL_INVALID);
      input.focus();
      return;
    }

    if (step === "email") {
      setError(null);
      setStep("password");
      return;
    }

    setError(null);
    setIsSubmitting(true);
    try {
      let retryAfter: string | null = null;
      const response = await authClient.signIn.email(
        {
          email,
          password,
          callbackURL: target,
        },
        {
          onError: (context) => {
            if (context.response.status === 429) {
              retryAfter = context.response.headers.get("X-Retry-After");
            }
          },
        },
      );
      if (response.error) {
        setError(
          response.error.status === 429
            ? rateLimitMessage(retryAfter)
            : authErrorMessage(response.error, "Incorrect email or password"),
        );
        return;
      }

      const session = await authClient.getSession();
      if (session.data) authClient.hydrateSession(session.data);
      await navigate({ href: target });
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
          <Link
            className="text-fg underline"
            to="/sign-up"
            search={next === undefined ? {} : { next }}
          >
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
        noValidate
        className="grid gap-4"
        onSubmit={(event) => {
          event.preventDefault();
          void submit();
        }}
      >
        <AuthField
          inputRef={emailRef}
          required
          invalid={error === EMAIL_INVALID}
          label="Email or identifier"
          name="email"
          type="email"
          value={email}
          onChange={(v) => {
            setEmail(v);
            if (error === EMAIL_INVALID) setError(null);
          }}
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
