import { authClient, authErrorMessage } from "@/lib/auth";
import { switchOrganization } from "@/lib/bootCache";
import { queryClient } from "@/lib/query";

const INVALID_LINK = "This invitation link is not valid.";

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
