import { createApiClient } from "@/api/client";

import { authClient } from "./auth";
import { handleUnauthorized } from "./authRedirect";

// One JWT per session and organization, reused until 30 s before it expires. Minting one per
// request ran a busy screen into the auth service's rate limit (100 per 10 s); the failed mint sent
// the request without a token, and that 401 signed the user out. Any session change (sign-in,
// sign-out, organization switch, accepted invitation) drops the cached token. An organization switch
// also drops the token synchronously via resetSessionToken() because Better Auth flips
// $sessionSignal only after a 10 ms timeout.
let cached: { token: string; expiresAt: number } | null = null;
let minting: Promise<string | null> | null = null;
let generation = 0;

export function resetSessionToken(): void {
  generation += 1;
  cached = null;
  minting = null;
}

authClient.$store.listen("$sessionSignal", resetSessionToken);

function expiresAt(token: string): number {
  try {
    const payload =
      token.split(".")[1]?.replace(/-/g, "+").replace(/_/g, "/") ?? "";
    const { exp } = JSON.parse(atob(payload)) as { exp?: number };
    return typeof exp === "number" ? exp * 1000 : 0;
  } catch {
    return 0;
  }
}

export function sessionToken(): Promise<string | null> {
  if (cached !== null && cached.expiresAt - Date.now() > 30_000) {
    return Promise.resolve(cached.token);
  }
  const mintedFor = generation;
  minting ??= authClient
    .token()
    .then((response) => {
      const token = response.data?.token ?? null;
      if (mintedFor === generation) {
        cached = token === null ? null : { token, expiresAt: expiresAt(token) };
      }
      return token;
    })
    .finally(() => {
      if (mintedFor === generation) minting = null;
    });
  return minting;
}

export const apiClient = createApiClient({
  baseUrl: import.meta.env.VITE_API_BASE_URL,
  getToken: sessionToken,
});

apiClient.use({
  onResponse: ({ response }) => {
    if (response.status === 401) {
      void handleUnauthorized().catch(() => undefined);
    }
    return response;
  },
});
