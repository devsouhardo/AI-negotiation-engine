import { QueryClientProvider, useQuery } from "@tanstack/react-query";
import {
  createRootRoute,
  Outlet,
  useLocation,
  useNavigate,
  useRouterState,
} from "@tanstack/react-router";
import { useEffect, useState } from "react";
import type { ReactNode } from "react";

import { AppShell } from "@/components/AppShell";
import { AuthError } from "@/components/AuthPage";
import { SignOutButton } from "@/components/SignOutButton";
import { Skeleton } from "@/components/ui/states";
import { authClient, guardState } from "@/lib/auth";
import { safeNext } from "@/lib/authRedirect";
import { readBoot, releaseTenantHold, writeBoot } from "@/lib/bootCache";
import { acceptAndActivate } from "@/lib/invitation";
import { queryClient } from "@/lib/query";
import {
  CHROMELESS_PATHS,
  gateDecision,
  useTenantStatus,
  type TenantStatus,
} from "@/lib/tenantGate";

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

// Paths that never sit inside the app shell, even optimistically.
const NO_SHELL_PATHS = new Set(["/create-organization", "/provision"]);

/**
 * True when this tab rendered this path inside the shell before (a boot record exists),
 * so a reload can paint the shell and its last data while auth answers (#770).
 */
function canBootShell(pathname: string, orgId: string | null | undefined): boolean {
  if (CHROMELESS_PATHS.has(pathname) || NO_SHELL_PATHS.has(pathname)) return false;
  const boot = readBoot();
  return boot !== null && (orgId === undefined || boot.orgId === orgId);
}

export function SessionGate({ children }: { children: ReactNode }) {
  const session = authClient.useSession();
  const location = useLocation();
  const navigate = useNavigate();

  const isPublic = PUBLIC_PATHS.has(location.pathname);
  // While a navigation is pending, location is already the target but the Outlet still
  // renders the previous match. Redirecting a signed-out /policy visit to /sign-in would
  // otherwise mount /policy for that window and fire its API reads, whose 401 signs out and
  // navigates again. Render signed-out children only once the rendered match is public too.
  const renderedPath = useRouterState({
    select: (state) => (state.resolvedLocation ?? state.location).pathname,
  });
  const renderPublic = isPublic && PUBLIC_PATHS.has(renderedPath);
  const next = safeNext(location.href);

  useEffect(() => {
    // Signed out: whatever a booted tab held belongs to no one.
    if (!session.isPending && session.data === null) void releaseTenantHold(queryClient, true);
  }, [session.data, session.isPending]);

  useEffect(() => {
    if (!session.isPending && session.data === null && !isPublic) {
      void navigate({
        to: "/sign-in",
        search: next === undefined ? {} : { next },
        replace: true,
      });
    }
  }, [isPublic, navigate, next, session.data, session.isPending]);

  if (session.isPending) {
    return canBootShell(location.pathname, undefined) ? (
      <AppShell>
        <PageSkeleton />
      </AppShell>
    ) : (
      <Loading />
    );
  }
  if (session.data === null) return renderPublic ? <>{children}</> : null;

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
  const navigate = useNavigate();

  const guard = guardState(
    { data: sessionData, isPending: false },
    organization,
  );
  // A tab that showed this organization last time keeps its shell up while the organization
  // loads (#770). The page itself waits for membership: it may read role and tenant data.
  const sessionOrgId = activeOrganizationId(sessionData);
  const booted =
    guard === "loading" && sessionOrgId !== null && canBootShell(location.pathname, sessionOrgId);
  const orgId = organization.data?.id ?? null;
  const state = guard;

  const shouldProbe =
    state === "ready" &&
    !CHROMELESS_PATHS.has(location.pathname) &&
    location.pathname !== "/create-organization";

  const tenantQuery = useTenantStatus(shouldProbe ? orgId : null);

  const tenantStatus: TenantStatus | "pending" | "error" = !shouldProbe
    ? "pending"
    : tenantQuery.isPending
      ? orgId !== null && canBootShell(location.pathname, orgId)
        ? "provisioned"
        : "pending"
      : tenantQuery.isError
        ? "error"
        : tenantQuery.data;

  const decision = gateDecision({
    state,
    pathname: location.pathname,
    tenant: tenantStatus,
    isOwner: undefined,
  });

  const confirmedName =
    guard === "ready" && tenantQuery.data === "provisioned"
      ? organization.data?.name
      : undefined;
  const resolvedOrgId = organization.isPending ? undefined : (organization.data?.id ?? null);
  const tenantKnown = !shouldProbe || tenantQuery.data !== undefined || tenantQuery.isError;
  const provisioned = !shouldProbe || tenantQuery.data === "provisioned";
  useEffect(() => {
    if (resolvedOrgId === undefined) return;
    // Release a held tab (boot or organization switch) once the tenant is known. Held work is
    // dropped when the user has no organization, the tenant is not provisioned (it would only
    // answer 403) or another organization than the boot one is active.
    if (resolvedOrgId !== null && !tenantKnown) return;
    const bootOrg = readBoot()?.orgId;
    const stale =
      resolvedOrgId === null || !provisioned || (bootOrg !== undefined && bootOrg !== resolvedOrgId);
    void releaseTenantHold(queryClient, stale);
  }, [resolvedOrgId, tenantKnown, provisioned]);

  useEffect(() => {
    if (orgId !== null && confirmedName !== undefined) {
      writeBoot({ orgId, orgName: confirmedName });
    }
  }, [orgId, confirmedName]);

  const redirectTo = decision.kind === "redirect" ? decision.to : null;
  useEffect(() => {
    if (redirectTo) {
      void navigate({ to: redirectTo, replace: true });
    }
  }, [navigate, redirectTo]);

  if (booted) {
    return (
      <AppShell>
        <PageSkeleton />
      </AppShell>
    );
  }

  if (shouldProbe && tenantStatus === "not-provisioned") {
    return (
      <OwnerGate
        state={state}
        pathname={location.pathname}
        organizationName={organization.data?.name}
      >
        {children}
      </OwnerGate>
    );
  }

  if (decision.kind === "loading" || decision.kind === "redirect") {
    return <Loading />;
  }
  if (decision.kind === "render") {
    return <>{children}</>;
  }
  if (decision.kind === "no-organization") {
    return <NotProvisioned />;
  }
  if (decision.kind === "not-set-up") {
    return <NotSetUp organizationName={organization.data?.name} />;
  }
  return <AppShell>{children}</AppShell>;
}

function OwnerGate({
  state,
  pathname,
  organizationName,
  children,
}: {
  state: ReturnType<typeof guardState>;
  pathname: string;
  organizationName?: string | undefined;
  children: ReactNode;
}) {
  const memberRole = authClient.useActiveMemberRole();
  const navigate = useNavigate();
  const isOwner = memberRole.isPending
    ? undefined
    : memberRole.data?.role === "owner";
  const decision = gateDecision({
    state,
    pathname,
    tenant: "not-provisioned",
    isOwner,
  });
  const redirectTo = decision.kind === "redirect" ? decision.to : null;
  useEffect(() => {
    if (redirectTo) void navigate({ to: redirectTo, replace: true });
  }, [navigate, redirectTo]);
  if (decision.kind === "render") return <>{children}</>;
  if (decision.kind === "not-set-up")
    return <NotSetUp organizationName={organizationName} />;
  return <Loading />;
}

/** The page area while a booted tab confirms its membership: the real shell around a skeleton. */
function PageSkeleton() {
  return (
    <div role="status" aria-label="Loading">
      <span className="sr-only">Loading</span>
      <Skeleton className="h-4 w-40" />
      <Skeleton className="mt-2 h-2.5 w-72" />
      {Array.from({ length: 6 }, (_, index) => (
        <Skeleton key={index} className="mt-6 h-2.5 w-full max-w-3xl" />
      ))}
    </div>
  );
}

function activeOrganizationId(sessionData: object): string | null {
  const session = (sessionData as { session?: { activeOrganizationId?: unknown } }).session;
  return typeof session?.activeOrganizationId === "string" ? session.activeOrganizationId : null;
}

/** The app's shape while the session is checked on a first visit: sidebar, header and rows, no text. */
function Loading() {
  return (
    <div role="status" aria-label="Loading" className="flex min-h-screen bg-bg">
      <span className="sr-only">Loading</span>
      <div className="hidden w-56 shrink-0 space-y-4 border-r border-line p-4 md:block">
        <Skeleton className="h-3 w-16" />
        <Skeleton className="h-2.5 w-28" />
        {Array.from({ length: 7 }, (_, index) => (
          <Skeleton key={index} className="mt-6 h-2.5 w-32" />
        ))}
      </div>
      <div className="flex-1">
        <div className="h-12 border-b border-line" />
        <div className="p-4">
          <Skeleton className="h-4 w-40" />
          <Skeleton className="mt-2 h-2.5 w-72" />
          {Array.from({ length: 6 }, (_, index) => (
            <Skeleton key={index} className="mt-6 h-2.5 w-full max-w-3xl" />
          ))}
        </div>
      </div>
    </div>
  );
}

function roleLabel(role: string): string {
  if (role === "admin" || role === "owner") return "admin";
  if (role === "member") return "buyer";
  return role;
}

function NotProvisioned() {
  const navigate = useNavigate();
  const [error, setError] = useState<string | null>(null);
  const [acceptingId, setAcceptingId] = useState<string | null>(null);

  const invitationsQuery = useQuery({
    queryKey: ["user-invitations"],
    queryFn: async () => {
      const response = await authClient.organization.listUserInvitations();
      if (response.error) {
        throw new Error(response.error.message ?? "Unable to load invitations");
      }
      return response.data;
    },
    retry: false,
  });

  const now = new Date();
  const pendingInvitations = (invitationsQuery.data ?? []).filter((inv) => {
    return new Date(inv.expiresAt) > now;
  });

  async function handleAccept(invitationId: string): Promise<void> {
    setError(null);
    setAcceptingId(invitationId);
    try {
      const errMsg = await acceptAndActivate(invitationId);
      if (errMsg) {
        setError(errMsg);
      } else {
        await navigate({ to: "/" });
      }
    } finally {
      setAcceptingId(null);
    }
  }

  return (
    <main
      data-testid="not-provisioned"
      className="min-h-screen bg-bg p-6 text-sm text-fg"
    >
      <h1 className="text-base font-semibold">Organization required</h1>
      <p className="mt-2 text-xs text-mut">
        Your account is not provisioned for an organization yet.
      </p>
      <AuthError message={error} />
      {pendingInvitations.length > 0 ? (
        <section
          data-testid="pending-invitations"
          className="mt-6 grid max-w-md gap-3"
        >
          <h2 className="text-xs font-semibold text-mut">
            {pendingInvitations.length === 1
              ? "You have a pending invitation"
              : "You have pending invitations"}
          </h2>
          <ul className="grid gap-2">
            {pendingInvitations.map((inv) => (
              <li
                key={inv.id}
                className="flex items-center justify-between border border-line p-3"
              >
                <div>
                  <div className="font-medium text-fg">
                    {inv.organizationName}
                  </div>
                  <div className="text-xs text-mut">{roleLabel(inv.role)}</div>
                </div>
                <button
                  type="button"
                  aria-label={`Accept invitation to ${inv.organizationName}`}
                  disabled={acceptingId !== null}
                  onClick={() => void handleAccept(inv.id)}
                  className="border border-fg px-3 py-1.5 text-xs text-fg hover:bg-fg hover:text-bg disabled:cursor-not-allowed disabled:opacity-50"
                >
                  {acceptingId === inv.id ? "Accepting..." : "Accept"}
                </button>
              </li>
            ))}
          </ul>
        </section>
      ) : null}
      <div className="mt-5 flex items-center gap-3">
        <a
          className="inline-block border border-fg px-3 py-2 text-xs hover:bg-fg hover:text-bg"
          href="/create-organization"
        >
          Create organization
        </a>
        <SignOutButton />
      </div>
    </main>
  );
}

function NotSetUp({
  organizationName,
}: {
  organizationName?: string | undefined;
}) {
  return (
    <main
      data-testid="tenant-not-set-up"
      className="min-h-screen bg-bg p-6 text-sm text-fg"
    >
      <h1 className="text-base font-semibold">Organization not set up</h1>
      <p className="mt-2 text-xs text-mut">
        Your organization is not set up yet, ask its owner.
      </p>
      {organizationName ? (
        <p className="mt-1 text-xs text-mut">{organizationName}</p>
      ) : null}
      <div className="mt-5 flex items-center gap-3">
        <SignOutButton />
      </div>
    </main>
  );
}
