import { queryOptions } from "@tanstack/react-query";

import { authClient, authErrorMessage } from "@/lib/auth";
import { switchOrganization } from "@/lib/bootCache";
import { queryClient } from "@/lib/query";

const INVALID_LINK = "This invitation link is not valid.";

/** What a signed-out invitee may read before signing in (apps/auth app.ts, invitation-preview). */
export type InvitationPreview = {
  organizationName: string;
  inviterEmail: string;
  role: string;
};

function isPreview(value: unknown): value is InvitationPreview {
  return (
    typeof value === "object" &&
    value !== null &&
    "organizationName" in value &&
    typeof value.organizationName === "string" &&
    "inviterEmail" in value &&
    typeof value.inviterEmail === "string" &&
    "role" in value &&
    typeof value.role === "string"
  );
}

/**
 * The invitation behind an id, or null when it is unknown, used, cancelled, expired or malformed.
 * Throws when the auth service did not answer: callers then show the page without the organization.
 */
export async function fetchInvitationPreview(
  id: string,
): Promise<InvitationPreview | null> {
  const response = await fetch(
    `/api/auth/invitation-preview?id=${encodeURIComponent(id)}`,
  );
  if (response.status === 404 || response.status === 400) return null;
  if (!response.ok) {
    throw new Error(`invitation preview answered ${String(response.status)}`);
  }
  const body: unknown = await response.json();
  if (!isPreview(body)) throw new Error("invitation preview: unexpected answer");
  return body;
}

export function invitationPreviewQuery(id: string | undefined) {
  return queryOptions({
    queryKey: ["invitation-preview", id],
    queryFn: () => fetchInvitationPreview(id ?? ""),
    enabled: id !== undefined,
    retry: false,
    staleTime: 60_000,
    // Not a tenant request: it runs even while a booted tab holds the rest.
    networkMode: "always",
  });
}

/** Better Auth's organization role in the app's words: owner and admin are admins, member a buyer. */
export function roleLabel(role: string): string {
  if (role === "admin" || role === "owner") return "admin";
  if (role === "member") return "buyer";
  return role;
}

/** "invited you as a buyer", and what that role may do (docs/glossary.md, Buyer, Admin). */
export function invitedAs(role: string): { role: string; may: string } {
  const label = roleLabel(role);
  if (label === "buyer") {
    return { role: "a buyer", may: "Buyers review, draft and approve medium-risk asks." };
  }
  if (label === "admin") {
    return {
      role: "an admin",
      may: "Admins approve every ask and change policy and settings.",
    };
  }
  return { role: label, may: "" };
}

export function invitationCallbackURL(id: string): string {
  return `/accept-invitation?id=${encodeURIComponent(id)}&accept=true`;
}

export function validateInvitationSearch(
  search: Record<string, unknown>,
): { invitation?: string } {
  return typeof search.invitation === "string"
    ? { invitation: search.invitation }
    : {};
}

// The accept page remounts while the session picks up the new organization, and a
// second accept of the same invitation answers 400. Every caller shares one attempt;
// a failed one is forgotten so the user can retry.
const attempts = new Map<string, Promise<string | null>>();

export function acceptAndActivate(invitationId: string): Promise<string | null> {
  let attempt = attempts.get(invitationId);
  if (attempt === undefined) {
    attempt = acceptOnce(invitationId).then((error) => {
      if (error !== null) attempts.delete(invitationId);
      return error;
    });
    attempts.set(invitationId, attempt);
  }
  return attempt;
}

export function forgetInvitationAttempts(): void {
  attempts.clear();
}

async function acceptOnce(invitationId: string): Promise<string | null> {
  try {
    const response = await authClient.organization.acceptInvitation({
      invitationId,
    });
    if (response.error) {
      if ("code" in response.error && response.error.code === "INVALID_ID") {
        return INVALID_LINK;
      }
      return authErrorMessage(response.error, "Unable to accept invitation");
    }

    // Accepting writes the active organization to the session row but not to the
    // session cookie the auth service caches for 5 minutes; without this the app
    // shows "organization required" until that cache expires.
    await switchOrganization(queryClient, response.data.invitation.organizationId);
    return null;
  } catch (err) {
    return authErrorMessage(err, "Unable to accept invitation");
  }
}
