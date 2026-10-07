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

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

export function authErrorMessage(error: unknown, fallback: string): string {
  if (error instanceof Error && error.message.trim() !== "") {
    return error.message;
  }
  if (
    isRecord(error) &&
    typeof error.message === "string" &&
    error.message.trim() !== ""
  ) {
    return error.message;
  }
  return fallback;
}

// Better Auth answers a rate-limited request with 429 and X-Retry-After in seconds.
export function rateLimitMessage(retryAfter: string | null): string {
  const seconds =
    retryAfter !== null && /^\d+$/.test(retryAfter) ? Number(retryAfter) : NaN;
  if (seconds >= 1 && seconds <= 3600) {
    return `Too many attempts. Try again in ${String(seconds)} ${seconds === 1 ? "second" : "seconds"}.`;
  }
  return "Too many attempts. Try again later.";
}
