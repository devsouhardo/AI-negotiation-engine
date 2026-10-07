import { useEffect, useRef, useState } from "react";
import { createFileRoute, Link, useNavigate } from "@tanstack/react-router";

import { SignOutButton } from "@/components/SignOutButton";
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
  rateLimitMessage,
  setFieldError,
  validateEmail,
  validatePassword,
} from "@/lib/auth";
import { safeNext } from "@/lib/authRedirect";
import {
  invitationCallbackURL,
  validateInvitationSearch,
} from "@/lib/invitation";

export const Route = createFileRoute("/sign-in")({
  validateSearch: (
    search: Record<string, unknown>,
  ): { invitation?: string; next?: string } => {
    const next = safeNext(search.next);
    return {
      ...validateInvitationSearch(search),
      ...(next === undefined ? {} : { next }),
    };
  },
  component: SignIn,
});

export function SignIn() {
  const navigate = useNavigate();
  const session = authClient.useSession();
  const { invitation, next } = Route.useSearch();
  const target = invitation ? invitationCallbackURL(invitation) : (next ?? "/");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [step, setStep] = useState<"email" | "password">("email");
  const [fieldErrors, setFieldErrors] = useState<AuthFieldErrors>({});
  const [error, setError] = useState<string | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);

  const emailRef = useRef<HTMLInputElement>(null);
  const passwordRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    (step === "email" ? emailRef : passwordRef).current?.focus();
  }, [step]);

  async function submit(): Promise<void> {
    if (step === "email") {
      const emailError = validateEmail(email);
      if (emailError) {
        setFieldErrors({ email: emailError });
        emailRef.current?.focus();
        return;
      }
      setFieldErrors({});
      setError(null);
      setStep("password");
      return;
    }

    const emailError = validateEmail(email);
    if (emailError) {
      setFieldErrors({ email: emailError });
      setStep("email");
      return;
    }

    const passwordError = validatePassword(password, { isNew: false });
    if (passwordError) {
      setFieldErrors({ password: passwordError });
      passwordRef.current?.focus();
      return;
    }

    setFieldErrors({});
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
        if (response.error.status === 429) {
          setError(rateLimitMessage(retryAfter));
          return;
        }
        const err = authError(response.error, "Incorrect email or password.");
        if (err.field) {
          setFieldErrors({ [err.field]: err.message });
          (err.field === "email" ? emailRef : passwordRef).current?.focus();
        } else {
          setError(err.message);
        }
        return;
      }

      const session = await authClient.getSession();
      if (session.data) authClient.hydrateSession(session.data);
      if (invitation) {
        await navigate({
          to: "/accept-invitation",
          search: { id: invitation, accept: true },
        });
      } else {
        await navigate({ href: target });
      }
    } catch (submitError) {
      const err = authError(submitError, "Incorrect email or password.");
      if (err.field) {
        setFieldErrors({ [err.field]: err.message });
        (err.field === "email" ? emailRef : passwordRef).current?.focus();
      } else {
        setError(err.message);
      }
    } finally {
      setIsSubmitting(false);
    }
  }

  if (!session.isPending && session.data !== null && !isSubmitting) {
    return (
      <AuthPage title="Signed in">
        <div className="grid gap-4">
          <p className="text-xs text-mut">
            Signed in as{" "}
            <span className="text-fg">{session.data.user.email}</span>
          </p>
          <div className="flex items-center gap-3">
            <button
              type="button"
              className="border border-fg px-3 py-2 text-xs text-fg hover:bg-fg hover:text-bg"
              onClick={() => {
                void navigate({ to: "/" });
              }}
            >
              Continue
            </button>
            <SignOutButton />
          </div>
        </div>
      </AuthPage>
    );
  }

  return (
    <AuthPage
      title="Sign in"
      footer={
        <>
          <Link
            className={authLinkClass}
            to="/sign-up"
            search={
              invitation
                ? { invitation }
                : next === undefined
                  ? {}
                  : { next }
            }
          >
            Create an account
          </Link>
          <span className="px-1 text-mut">·</span>
          <Link className={authLinkClass} to="/forgot-password">
            Forgot password?
          </Link>
        </>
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
        {invitation ? (
          <p className="text-xs text-mut">Sign in to accept your invitation.</p>
        ) : null}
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
          autoComplete="username"
          inputRef={emailRef}
          error={fieldErrors.email}
        />
        {step === "password" ? (
          <AuthField
            label="Password"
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
                    validatePassword(val, { isNew: false }),
                  ),
                );
              }
            }}
            autoComplete="current-password"
            inputRef={passwordRef}
            error={fieldErrors.password}
          />
        ) : null}
        <AuthError message={error} />
        <div className="flex items-center gap-3">
          {step === "password" ? (
            <button
              type="button"
              className="inline-flex min-h-11 items-center text-xs text-mut underline"
              onClick={() => {
                setFieldErrors({});
                setError(null);
                setStep("email");
              }}
            >
              Back
            </button>
          ) : null}
          <button
            type="submit"
            disabled={isSubmitting}
            className={`${authButtonClass} disabled:cursor-wait`}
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
