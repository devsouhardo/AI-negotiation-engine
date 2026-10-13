import { organizationClient, jwtClient } from "better-auth/client/plugins";
import { createAuthClient } from "better-auth/react";

export const authClient = createAuthClient({
  baseURL: window.location.origin,
  plugins: [organizationClient(), jwtClient()],
});

export type AppRole = "admin" | "buyer";

export type GuardSession = {
  data: object | null;
  isPending: boolean;
};

export type GuardOrganization = {
  data: { id: string; name: string } | null;
  isPending: boolean;
};

export type GuardState = "loading" | "signed-out" | "no-organization" | "ready";

export function guardState(
  session: GuardSession,
  organization: GuardOrganization,
): GuardState {
  if (session.isPending) return "loading";
  if (session.data === null) return "signed-out";
  if (organization.isPending) return "loading";
  if (organization.data === null) return "no-organization";
  return "ready";
}

export function useRole(): AppRole | undefined {
  const session = authClient.useSession();
  const organization = authClient.useActiveOrganization();
  const memberRole = authClient.useActiveMemberRole();

  if (
    session.isPending ||
    organization.isPending ||
    memberRole.isPending ||
    session.data === null ||
    organization.data === null ||
    memberRole.data === null
  ) {
    return undefined;
  }

  if (memberRole.data.role === "owner" || memberRole.data.role === "admin") {
    return "admin";
  }
  if (memberRole.data.role === "member") return "buyer";
  return undefined;
}

export function isAdmin(role: AppRole | undefined): boolean {
  return role === "admin";
}

// Better Auth defaults, matched by minPasswordLength/maxPasswordLength in apps/auth/src/auth.ts
export const MIN_PASSWORD_LENGTH = 8;
export const MAX_PASSWORD_LENGTH = 128;

export type AuthFormField = "name" | "email" | "password";
export type AuthFieldErrors = Partial<Record<AuthFormField, string>>;

// Set a field's message, or clear it when the validator now passes, so a field's
// error disappears as the user fixes it. Keeps the key absent (not undefined) for
// exactOptionalPropertyTypes.
export function setFieldError(
  errors: AuthFieldErrors,
  field: AuthFormField,
  message: string | undefined,
): AuthFieldErrors {
  const next: AuthFieldErrors = {};
  for (const key of ["name", "email", "password"] as const) {
    const value = key === field ? message : errors[key];
    if (value) next[key] = value;
  }
  return next;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

export function authError(
  error: unknown,
  fallback: string,
): { field?: AuthFormField; message: string } {
  if (isRecord(error)) {
    const code = typeof error.code === "string" ? error.code : undefined;
    const status = typeof error.status === "number" ? error.status : undefined;

    if (status === 429) {
      return { message: "Too many attempts. Wait a few seconds and try again." };
    }

    switch (code) {
      case "INVALID_EMAIL_OR_PASSWORD":
        return { message: "Incorrect email or password." };
      case "EMAIL_NOT_VERIFIED":
        return {
          message: "Verify your email first. Check your inbox for the link.",
        };
      case "INVALID_EMAIL":
        return {
          field: "email",
          message: "Enter a valid email address, like name@company.com.",
        };
      case "PASSWORD_TOO_SHORT":
        return {
          field: "password",
          message: `Use at least ${String(MIN_PASSWORD_LENGTH)} characters.`,
        };
      case "PASSWORD_TOO_LONG":
        return {
          field: "password",
          message: `Use at most ${String(MAX_PASSWORD_LENGTH)} characters.`,
        };
      case "USER_ALREADY_EXISTS":
      case "USER_ALREADY_EXISTS_USE_ANOTHER_EMAIL":
        return {
          field: "email",
          message: "An account with this email already exists. Sign in instead.",
        };
      case "INVALID_TOKEN":
      case "TOKEN_EXPIRED":
        return {
          message:
            "This reset link is invalid or has expired. Request a new one.",
        };
      case "ORGANIZATION_ALREADY_EXISTS":
      case "ORGANIZATION_SLUG_ALREADY_TAKEN":
        return {
          field: "name",
          message:
            "An organization with this name already exists. Choose another name.",
        };
      default:
        break;
    }
  }

  return { message: fallback };
}

export function authErrorMessage(error: unknown, fallback: string): string {
  return authError(error, fallback).message;
}

export function validateEmail(v: string): string | undefined {
  const trimmed = v.trim();
  if (trimmed === "") return "Enter your email address.";
  if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(trimmed)) {
    return "Enter a valid email address, like name@company.com.";
  }
  return undefined;
}

export function validatePassword(
  v: string,
  { isNew }: { isNew: boolean },
): string | undefined {
  if (v === "") {
    return isNew
      ? `Enter a password of at least ${String(MIN_PASSWORD_LENGTH)} characters.`
      : "Enter your password.";
  }
  if (isNew) {
    if (v.length < MIN_PASSWORD_LENGTH) {
      return `Use at least ${String(MIN_PASSWORD_LENGTH)} characters.`;
    }
    if (v.length > MAX_PASSWORD_LENGTH) {
      return `Use at most ${String(MAX_PASSWORD_LENGTH)} characters.`;
    }
  }
  return undefined;
}

export function validateRequired(
  v: string,
  message: string,
): string | undefined {
  if (v.trim() === "") return message;
  return undefined;
}

// Better Auth answers a rate-limited request with 429 and X-Retry-After in seconds. A missing or
// nonsense header (#669) is null: the wait is unknown.
export function retryAfterSeconds(retryAfter: string | null): number | null {
  const seconds =
    retryAfter !== null && /^\d+$/.test(retryAfter) ? Number(retryAfter) : NaN;
  return seconds >= 1 && seconds <= 3600 ? seconds : null;
}

export function rateLimitMessage(retryAfter: string | null): string {
  const seconds = retryAfterSeconds(retryAfter);
  if (seconds !== null) {
    return `Too many attempts. Try again in ${String(seconds)} ${seconds === 1 ? "second" : "seconds"}.`;
  }
  return "Too many attempts. Try again later.";
}

// Where a verification link returns. Better Auth appends ?error=TOKEN_EXPIRED|INVALID_TOKEN on failure
// and returns the bare URL on success, so the marker tells /verify a link was followed. The key is
// "checked", not "status", because several routes already declare a "status" search param and a
// shared key would widen their type in the merged route-tree search schema.
export const VERIFY_CALLBACK_URL = "/verify?checked=verified";

export const USED_LINK_MESSAGE = "This link has expired or was already used.";

export function authErrorCode(error: unknown): string | undefined {
  return isRecord(error) && typeof error.code === "string"
    ? error.code
    : undefined;
}

// Better Auth reports a consumed, expired or tampered reset or verification token with these codes.
export function isUsedLinkError(code: unknown): boolean {
  return code === "INVALID_TOKEN" || code === "TOKEN_EXPIRED";
}
