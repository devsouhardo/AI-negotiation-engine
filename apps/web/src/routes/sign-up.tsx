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
  type AuthFieldErrors,
  MIN_PASSWORD_LENGTH,
  setFieldError,
  validateEmail,
  validatePassword,
  validateRequired,
  VERIFY_CALLBACK_URL,
} from "@/lib/auth";
import { safeNext } from "@/lib/authRedirect";
import {
  invitationCallbackURL,
  validateInvitationSearch,
} from "@/lib/invitation";

export const Route = createFileRoute("/sign-up")({
  validateSearch: (
    search: Record<string, unknown>,
  ): { invitation?: string; next?: string } => {
    const next = safeNext(search.next);
    return {
      ...validateInvitationSearch(search),
      ...(next === undefined ? {} : { next }),
    };
  },
  component: SignUp,
});

export function SignUp() {
  const navigate = useNavigate();
  const { invitation, next } = Route.useSearch();
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [fieldErrors, setFieldErrors] = useState<AuthFieldErrors>({});
  const [error, setError] = useState<string | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);

  const nameRef = useRef<HTMLInputElement>(null);
  const emailRef = useRef<HTMLInputElement>(null);
  const passwordRef = useRef<HTMLInputElement>(null);
  const refs = { name: nameRef, email: emailRef, password: passwordRef };

  useEffect(() => {
    nameRef.current?.focus();
  }, []);

  function showFailure(failure: unknown): void {
    const err = authError(failure, "Unable to create account.");
    if (err.field) {
      setFieldErrors({ [err.field]: err.message });
      refs[err.field].current?.focus();
    } else {
      setError(err.message);
    }
  }

  async function submit(): Promise<void> {
    const errors: AuthFieldErrors = {};
    const nameError = validateRequired(name, "Enter your name.");
    const emailError = validateEmail(email);
    const passwordError = validatePassword(password, { isNew: true });
    if (nameError) errors.name = nameError;
    if (emailError) errors.email = emailError;
    if (passwordError) errors.password = passwordError;

    setFieldErrors(errors);
    setError(null);
    const first = (["name", "email", "password"] as const).find((field) => errors[field]);
    if (first) {
      refs[first].current?.focus();
      return;
    }

    setIsSubmitting(true);
    try {
      const response = await authClient.signUp.email({
        name: name.trim(),
        email,
        password,
        // An invited user lands on /accept-invitation after verifying; otherwise
        // verification links return through /verify (?checked=verified), which
        // forwards a now-signed-in user on to `next` when one was carried in.
        callbackURL: invitation
          ? invitationCallbackURL(invitation)
          : next === undefined
            ? VERIFY_CALLBACK_URL
            : `${VERIFY_CALLBACK_URL}&next=${encodeURIComponent(next)}`,
      });
      if (response.error) {
        showFailure(response.error);
        return;
      }
      await navigate({
        to: "/verify",
        search: {
          email,
          ...(invitation ? { invitation } : next === undefined ? {} : { next }),
        },
      });
    } catch (submitError) {
      showFailure(submitError);
    } finally {
      setIsSubmitting(false);
    }
  }

  return (
    <AuthPage
      title="Create account"
      intro={
        invitation
          ? "Create an account with the email address the invitation was sent to."
          : undefined
      }
      footer={
        <>
          <span>Already have an account?</span>
          <Link
            className={authLinkClass}
            to="/sign-in"
            search={invitation ? { invitation } : next === undefined ? {} : { next }}
          >
            Sign in
          </Link>
        </>
      }
    >
      <form
        noValidate
        onSubmit={(event) => {
          event.preventDefault();
          void submit();
        }}
      >
        <AuthField
          label="Name"
          name="name"
          value={name}
          onChange={(val) => {
            setName(val);
            if (fieldErrors.name) {
              setFieldErrors((prev) =>
                setFieldError(prev, "name", validateRequired(val, "Enter your name.")),
              );
            }
          }}
          autoComplete="name"
          autoFocus
          maxLength={100}
          inputRef={nameRef}
          error={fieldErrors.name}
          locked={isSubmitting}
        />
        <AuthField
          label="Email"
          name="email"
          type="email"
          value={email}
          onChange={(val) => {
            setEmail(val);
            if (fieldErrors.email) {
              setFieldErrors((prev) => setFieldError(prev, "email", validateEmail(val)));
            }
          }}
          autoComplete="email"
          inputRef={emailRef}
          error={fieldErrors.email}
          locked={isSubmitting}
        />
        <AuthField
          label="Password"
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
          inputRef={passwordRef}
          error={fieldErrors.password}
          locked={isSubmitting}
        />
        <AuthError message={error} />
        <button type="submit" disabled={isSubmitting} className={authButtonClass()}>
          {isSubmitting ? "Creating account..." : "Create account"}
        </button>
      </form>
    </AuthPage>
  );
}
