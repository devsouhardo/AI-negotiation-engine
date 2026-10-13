import { useEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { createFileRoute, Link, useNavigate } from "@tanstack/react-router";

import { Journey, journeyLine } from "@/components/account/Journey";
import {
  authButtonClass,
  AuthError,
  AuthField,
  authLinkClass,
  AuthMessage,
  AuthPage,
  AuthWho,
} from "@/components/AuthPage";
import { SignOutButton } from "@/components/SignOutButton";
import {
  authClient,
  authError,
  authErrorCode,
  authErrorMessage,
  type AuthFieldErrors,
  rateLimitMessage,
  retryAfterSeconds,
  setFieldError,
  validateEmail,
  validatePassword,
  VERIFY_CALLBACK_URL,
} from "@/lib/auth";
import { safeNext } from "@/lib/authRedirect";
import {
  invitationCallbackURL,
  invitationPreviewQuery,
  validateInvitationSearch,
} from "@/lib/invitation";

export const Route = createFileRoute("/sign-in")({
  validateSearch: (
    search: Record<string, unknown>,
  ): { invitation?: string; next?: string; reset?: "done" } => {
    const next = safeNext(search.next);
    return {
      ...validateInvitationSearch(search),
      ...(next === undefined ? {} : { next }),
      ...(search.reset === "done" ? { reset: "done" as const } : {}),
    };
  },
  component: SignIn,
});

/** Seconds left on a rate limit, ticking once a second until `retryAt` (epoch ms) passes. */
function useRetryCountdown(): {
  waitSeconds: number;
  waitUntil: (seconds: number) => void;
} {
  const [retryAt, setRetryAt] = useState<number | null>(null);
  const [now, setNow] = useState(() => Date.now());

  useEffect(() => {
    if (retryAt === null) return;
    const timer = setInterval(() => {
      const tick = Date.now();
      if (tick >= retryAt) setRetryAt(null);
      else setNow(tick);
    }, 1000);
    return () => {
      clearInterval(timer);
    };
  }, [retryAt]);

  return {
    waitSeconds:
      retryAt === null ? 0 : Math.max(0, Math.ceil((retryAt - now) / 1000)),
    waitUntil: (seconds) => {
      const start = Date.now();
      setNow(start);
      setRetryAt(start + seconds * 1000);
    },
  };
}

// Direction B (decided 2026-10-12): the form on the left, what APRON does on the right. Email first,
// then the password with the email shown above it; an invitee sees the organization they are joining.
export function SignIn() {
  const navigate = useNavigate();
  const search = Route.useSearch();
  const session = authClient.useSession();
  const { invitation, next } = search;
  const preview = useQuery(invitationPreviewQuery(invitation));
  const joining = preview.data?.organizationName;
  const target = invitation ? invitationCallbackURL(invitation) : (next ?? "/");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [step, setStep] = useState<"email" | "password">("email");
  const [fieldErrors, setFieldErrors] = useState<AuthFieldErrors>({});
  const [error, setError] = useState<string | null>(null);
  const [resent, setResent] = useState(false);
  // The green "password was reset" note lasts until the next action.
  const [resetNote, setResetNote] = useState(search.reset === "done");
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [isResending, setIsResending] = useState(false);
  const [unverified, setUnverified] = useState(false);
  const { waitSeconds, waitUntil } = useRetryCountdown();
  // A rate limit with a known wait is true only until the wait is over.
  const [limit, setLimit] = useState<{ message: string; timed: boolean } | null>(null);
  const limitMessage =
    limit !== null && (!limit.timed || waitSeconds > 0) ? limit.message : null;

  const emailRef = useRef<HTMLInputElement>(null);
  const passwordRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    (step === "email" ? emailRef : passwordRef).current?.focus();
  }, [step]);

  function clearMessages(): void {
    setFieldErrors({});
    setError(null);
    setLimit(null);
    setResent(false);
    setUnverified(false);
    setResetNote(false);
  }

  function changeEmail(): void {
    clearMessages();
    setPassword("");
    setStep("email");
  }

  async function resendVerification(): Promise<void> {
    setError(null);
    setResent(false);
    setIsResending(true);
    try {
      const response = await authClient.sendVerificationEmail({
        email,
        callbackURL: invitation
          ? invitationCallbackURL(invitation)
          : VERIFY_CALLBACK_URL,
      });
      if (response.error) {
        setError(
          authErrorMessage(response.error, "Unable to resend verification email"),
        );
      } else {
        setResent(true);
      }
    } catch (resendError) {
      setError(authErrorMessage(resendError, "Unable to resend verification email"));
    } finally {
      setIsResending(false);
    }
  }

  function showFailure(failure: unknown): void {
    if (authErrorCode(failure) === "EMAIL_NOT_VERIFIED") setUnverified(true);
    const err = authError(failure, "Incorrect email or password.");
    if (err.field === "email") {
      setFieldErrors({ email: err.message });
      setStep("email");
    } else if (err.field) {
      setFieldErrors({ [err.field]: err.message });
      passwordRef.current?.focus();
    } else {
      setError(err.message);
      setPassword("");
      passwordRef.current?.focus();
    }
  }

  async function submit(): Promise<void> {
    if (step === "email") {
      const emailError = validateEmail(email);
      if (emailError) {
        setFieldErrors({ email: emailError });
        setResetNote(false);
        emailRef.current?.focus();
        return;
      }
      clearMessages();
      setStep("password");
      return;
    }

    const passwordError = validatePassword(password, { isNew: false });
    if (passwordError) {
      setFieldErrors({ password: passwordError });
      passwordRef.current?.focus();
      return;
    }

    clearMessages();
    setIsSubmitting(true);
    try {
      let retryAfter: string | null = null;
      const response = await authClient.signIn.email(
        { email, password, callbackURL: target },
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
          const seconds = retryAfterSeconds(retryAfter);
          setLimit({ message: rateLimitMessage(retryAfter), timed: seconds !== null });
          if (seconds !== null) waitUntil(seconds);
          return;
        }
        showFailure(response.error);
        return;
      }

      const signedIn = await authClient.getSession();
      if (signedIn.data) authClient.hydrateSession(signedIn.data);
      if (invitation) {
        await navigate({
          to: "/accept-invitation",
          search: { id: invitation, accept: true },
        });
      } else {
        await navigate({ href: target });
      }
    } catch (submitError) {
      showFailure(submitError);
    } finally {
      setIsSubmitting(false);
    }
  }

  const aside = <Journey joining={joining} />;
  const phoneLine = journeyLine(joining);
  const intro = invitation ? "Sign in to accept your invitation." : undefined;
  const signUpSearch = invitation ? { invitation } : next === undefined ? {} : { next };

  if (!session.isPending && session.data !== null && !isSubmitting) {
    return (
      <AuthPage
        title="Signed in"
        intro={
          <>
            Signed in as <span className="text-fg">{session.data.user.email}</span>
          </>
        }
        footer={<SignOutButton />}
        aside={aside}
        phoneLine={phoneLine}
      >
        <Link to="/" className={authButtonClass()}>
          Continue to Home
        </Link>
      </AuthPage>
    );
  }

  const createAccount = (
    <Link className={authLinkClass} to="/sign-up" search={signUpSearch}>
      Create an account
    </Link>
  );

  return (
    <AuthPage
      title="Sign in"
      intro={intro}
      aside={aside}
      phoneLine={phoneLine}
      footer={
        step === "email" ? (
          <>
            {createAccount}
            <span aria-hidden="true">·</span>
            <Link className={authLinkClass} to="/forgot-password">
              Forgot password?
            </Link>
          </>
        ) : (
          createAccount
        )
      }
    >
      <form
        noValidate
        onSubmit={(event) => {
          event.preventDefault();
          void submit();
        }}
      >
        {step === "email" ? (
          <>
            {resetNote ? (
              <AuthMessage tone="ok">
                Your password was reset. Sign in with the new password.
              </AuthMessage>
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
            <button type="submit" className={authButtonClass()}>
              Continue
            </button>
          </>
        ) : (
          <>
            <AuthWho email={email} onChange={changeEmail} />
            {/* Lets a password manager pair the saved password with this address. */}
            <input type="email" name="username" autoComplete="username" value={email} readOnly hidden />
            <AuthError message={limitMessage ?? error} />
            {unverified ? (
              <>
                {resent ? (
                  <AuthMessage tone="ok">A new verification link was sent.</AuthMessage>
                ) : null}
                <button
                  type="button"
                  disabled={isResending}
                  onClick={() => {
                    void resendVerification();
                  }}
                  className={authButtonClass("secondary")}
                >
                  {isResending ? "Sending..." : "Resend verification email"}
                </button>
              </>
            ) : (
              <>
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
                  action={
                    <Link className={authLinkClass} to="/forgot-password">
                      Forgot password?
                    </Link>
                  }
                  autoComplete="current-password"
                  inputRef={passwordRef}
                  error={fieldErrors.password}
                  locked={isSubmitting || waitSeconds > 0}
                />
                <button
                  type="submit"
                  disabled={isSubmitting || waitSeconds > 0}
                  className={authButtonClass()}
                >
                  {isSubmitting
                    ? "Signing in..."
                    : waitSeconds > 0
                      ? `Sign in in ${String(waitSeconds)} s`
                      : "Sign in"}
                </button>
              </>
            )}
          </>
        )}
      </form>
    </AuthPage>
  );
}
