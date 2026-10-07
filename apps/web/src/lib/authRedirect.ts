import { isApiError, type ApiError } from "@/api/client";

import { authClient } from "./auth";

// Auth screens never become a return target: landing back on them loops.
const AUTH_PATHS = new Set([
  "/sign-in",
  "/sign-up",
  "/verify",
  "/forgot-password",
  "/reset-password",
]);

function hasControlChar(value: string): boolean {
  for (let i = 0; i < value.length; i++) {
    const code = value.charCodeAt(i);
    if (code <= 0x1f || code === 0x7f) return true;
  }
  return false;
}

// A same-origin path for `?next=`, or undefined. Rejects absolute and protocol-relative URLs,
// backslashes and auth screens, so a crafted sign-in link cannot send a user off-site.
export function safeNext(value: unknown): string | undefined {
  if (typeof value !== "string") return undefined;
  if (
    !value.startsWith("/") ||
    value.startsWith("//") ||
    value.startsWith("/\\")
  ) {
    return undefined;
  }
  if (value.includes("\\") || hasControlChar(value)) return undefined;

  try {
    const origin =
      typeof window !== "undefined"
        ? window.location.origin
        : "http://localhost";
    const url = new URL(value, origin);
    if (url.origin !== origin) return undefined;
    if (AUTH_PATHS.has(url.pathname) || url.pathname === "/") return undefined;
    return url.pathname + url.search + url.hash;
  } catch {
    return undefined;
  }
}

export function currentNext(): string | undefined {
  if (typeof window === "undefined") return undefined;
  return safeNext(
    window.location.pathname + window.location.search + window.location.hash,
  );
}

export type NavigateToSignIn = (
  next: string | undefined,
) => void | Promise<void>;

let redirectInFlight: Promise<void> | null = null;

async function navigateToSignIn(next?: string): Promise<void> {
  const { router } = await import("@/router");
  await router.navigate({
    to: "/sign-in",
    search: next === undefined ? {} : { next },
    replace: true,
  });
}

export function handleUnauthorized(
  navigate: NavigateToSignIn = navigateToSignIn,
): Promise<void> {
  if (redirectInFlight !== null) return redirectInFlight;

  const next = currentNext();
  redirectInFlight = (async () => {
    try {
      await authClient.signOut();
    } finally {
      await navigate(next);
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
