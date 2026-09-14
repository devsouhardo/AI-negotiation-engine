import { isApiError, type ApiError } from "@/api/client";

import { authClient } from "./auth";

export type NavigateToSignIn = (path: "/sign-in") => void | Promise<void>;

let redirectInFlight: Promise<void> | null = null;

async function navigateToSignIn(): Promise<void> {
  const { router } = await import("@/router");
  await router.navigate({ to: "/sign-in", replace: true });
}

export function handleUnauthorized(
  navigate: NavigateToSignIn = navigateToSignIn,
): Promise<void> {
  if (redirectInFlight !== null) return redirectInFlight;

  redirectInFlight = (async () => {
    try {
      await authClient.signOut();
    } finally {
      await navigate("/sign-in");
    }
  })().finally(() => {
    redirectInFlight = null;
  });

  return redirectInFlight;
}

export async function handleApiError(
  error: unknown,
  navigate: NavigateToSignIn = navigateToSignIn,
): Promise<ApiError | undefined> {
  if (!isApiError(error)) return undefined;

  if (error.status === 401) {
    await handleUnauthorized(navigate);
    return undefined;
  }

  if (error.status === 403) return error;

  return undefined;
}
