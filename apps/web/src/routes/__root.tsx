import { QueryClientProvider } from "@tanstack/react-query";
import {
  createRootRoute,
  Outlet,
  useLocation,
  useNavigate,
} from "@tanstack/react-router";
import { useEffect } from "react";
import type { ReactNode } from "react";

import { AppShell } from "@/components/AppShell";
import { authClient, guardState } from "@/lib/auth";
import { safeNext } from "@/lib/authRedirect";
import { queryClient } from "@/lib/query";

export const Route = createRootRoute({
  component: RootComponent,
  notFoundComponent: RootNotFound,
});

function RootComponent() {
  return (
    <QueryClientProvider client={queryClient}>
      <SessionGate>
        <Outlet />
      </SessionGate>
    </QueryClientProvider>
  );
}

export function RootNotFound() {
  useEffect(() => {
    document.title = "Page not found · APRON";
  }, []);

  return (
    <section className="text-sm">
      <h1 className="text-base font-semibold">Page not found</h1>
      <p className="mt-2 text-xs text-mut">The requested page does not exist.</p>
      <a className="mt-4 inline-block text-xs underline hover:text-fg" href="/">
        Back to Overview
      </a>
    </section>
  );
}

// Paths a signed-out visitor may read. `/` and `/privacy` are here because
// Google's OAuth verification reviewer opens the registered homepage and
// privacy policy URLs without an account; a redirect to /sign-in fails review.
const PUBLIC_PATHS = new Set([
  "/",
  "/privacy",
  "/sign-in",
  "/sign-up",
  "/verify",
  "/forgot-password",
  "/reset-password",
  "/accept-invitation",
]);

// The subset that never gets the signed-in app chrome or the organization
// gate. `/` is not in it: a signed-in user still lands in the app there.
const CHROMELESS_PATHS = new Set([
  "/privacy",
  "/sign-in",
  "/sign-up",
  "/verify",
  "/forgot-password",
  "/reset-password",
  "/accept-invitation",
]);

const ORGANIZATION_SETUP_PATHS = new Set(["/create-organization", "/provision"]);

export function SessionGate({ children }: { children: ReactNode }) {
  const session = authClient.useSession();
  const location = useLocation();
  const navigate = useNavigate();

  const isPublic = PUBLIC_PATHS.has(location.pathname);
  const next = safeNext(location.href);

  useEffect(() => {
    if (!session.isPending && session.data === null && !isPublic) {
      void navigate({
        to: "/sign-in",
        search: next === undefined ? {} : { next },
        replace: true,
      });
    }
  }, [isPublic, navigate, next, session.data, session.isPending]);

  if (session.isPending) return <Loading />;
  if (session.data === null) return isPublic ? <>{children}</> : null;

  return (
    <OrganizationGate sessionData={session.data}>{children}</OrganizationGate>
  );
}

function OrganizationGate({
  sessionData,
  children,
}: {
  sessionData: object;
  children: ReactNode;
}) {
  const organization = authClient.useActiveOrganization();
  const location = useLocation();
  const state = guardState(
    { data: sessionData, isPending: false },
    organization,
  );

  if (state === "loading") return <Loading />;
  if (state === "signed-out") return null;
  if (CHROMELESS_PATHS.has(location.pathname)) return <>{children}</>;
  if (
    state === "no-organization" &&
    location.pathname !== "/create-organization"
  ) {
    return <NotProvisioned />;
  }
  // Organization setup runs before the API tenant exists, so no app chrome (its reads would 403).
  if (ORGANIZATION_SETUP_PATHS.has(location.pathname)) return <>{children}</>;
  return <AppShell>{children}</AppShell>;
}

function Loading() {
  return (
    <div role="status" className="p-4 text-xs text-mut">
      Loading
    </div>
  );
}

function NotProvisioned() {
  return (
    <main
      data-testid="not-provisioned"
      className="min-h-screen bg-bg p-6 text-sm text-fg"
    >
      <h1 className="text-base font-semibold">Organization required</h1>
      <p className="mt-2 text-xs text-mut">
        Your account is not provisioned for an organization yet.
      </p>
      <a
        className="mt-5 inline-block border border-fg px-3 py-2 text-xs hover:bg-fg hover:text-bg"
        href="/create-organization"
      >
        Create organization
      </a>
    </main>
  );
}
