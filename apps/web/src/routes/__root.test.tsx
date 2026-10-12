import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "@/api/client";

const mockedAuthClient = vi.hoisted(() => ({
  useActiveMemberRole: vi.fn(),
  useActiveOrganization: vi.fn(),
  useListOrganizations: vi.fn(),
  useSession: vi.fn(),
  organization: {
    listUserInvitations: vi.fn(),
    acceptInvitation: vi.fn(),
    setActive: vi.fn(),
  },
  signOut: vi.fn(),
  $store: { listen: vi.fn() },
}));
const routerMocks = vi.hoisted(() => ({
  navigate: vi.fn(),
  pathname: { current: "/" },
  href: { current: "/" },
  // The deepest match's path when a navigation has moved the matches ahead of the location.
  renderedPath: { current: null as string | null },
}));
const mockedApiClient = vi.hoisted(() => ({
  GET: vi.fn(),
  POST: vi.fn(),
}));

vi.mock("better-auth/client/plugins", () => ({
  jwtClient: vi.fn(),
  organizationClient: vi.fn(),
}));
vi.mock("better-auth/react", () => ({
  createAuthClient: vi.fn(() => mockedAuthClient),
}));
vi.mock("@tanstack/react-router", () => ({
  createRootRoute: vi.fn(() => ({})),
  Outlet: () => null,
  useLocation: (options?: {
    select?: (location: { pathname: string; href: string }) => unknown;
  }) => {
    const location = {
      pathname: routerMocks.pathname.current,
      href: routerMocks.href.current,
    };
    return options?.select ? options.select(location) : location;
  },
  useNavigate: () => routerMocks.navigate,
  useRouterState: ({
    select,
  }: {
    select: (state: { location: { pathname: string }; matches: Array<{ pathname: string }> }) => unknown;
  }) =>
    select({
      location: { pathname: routerMocks.pathname.current },
      matches: [{ pathname: routerMocks.renderedPath.current ?? routerMocks.pathname.current }],
    }),
  // AppShell (rendered via SessionGate once signed in) renders router Links.
  // Render a plain anchor that forwards ordinary DOM props and drops the
  // router-only ones (activeProps, inactiveProps, activeOptions, preload, ...).
  Link: ({
    to,
    children,
    className,
    onClick,
  }: {
    to: string;
    children?: ReactNode;
    className?: string;
    onClick?: () => void;
  }) => (
    <a href={to} className={className} onClick={onClick}>
      {children}
    </a>
  ),
}));
vi.mock("@/lib/apiClient", () => ({
  apiClient: mockedApiClient,
  resetSessionToken: vi.fn(),
}));

import { RootNotFound, SessionGate } from "./__root";

// The gate writes a boot record once a tenant is confirmed; start every test without one.
beforeEach(() => {
  sessionStorage.clear();
  routerMocks.renderedPath.current = null;
});

// SessionGate renders the real AppShell once signed in, and AppShell reads a
// React Query client; supply one so these tests can mount it.
function renderWithClient(ui: ReactNode) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>{ui}</QueryClientProvider>,
  );
}

function renderSignedOutAt(pathname: string, href?: string) {
  routerMocks.pathname.current = pathname;
  routerMocks.href.current = href ?? pathname;
  routerMocks.navigate.mockClear();
  mockedAuthClient.useSession.mockReturnValue({
    data: null,
    isPending: false,
  });

  return renderWithClient(
    <SessionGate>
      <p>policy body</p>
    </SessionGate>,
  );
}

function renderSignedInNoOrgAt(pathname = "/") {
  routerMocks.pathname.current = pathname;
  routerMocks.navigate.mockClear();
  mockedAuthClient.useSession.mockReturnValue({
    data: { user: { id: "u-1" } },
    isPending: false,
  });
  mockedAuthClient.useActiveOrganization.mockReturnValue({
    data: null,
    isPending: false,
  });
  // The merged OrganizationGate reads the active member role unconditionally
  // while computing the gate decision, so it must resolve even on the
  // no-organization path (where it is otherwise unused).
  mockedAuthClient.useActiveMemberRole.mockReturnValue({
    data: null,
    isPending: false,
  });

  return renderWithClient(
    <SessionGate>
      <p>app content</p>
    </SessionGate>,
  );
}

function renderSignedInAt(pathname: string) {
  routerMocks.pathname.current = pathname;
  routerMocks.navigate.mockClear();
  mockedAuthClient.useSession.mockReturnValue({
    data: { user: { id: "u-1" } },
    isPending: false,
  });
  // The real AppShell (rendered once the gate reaches the shell) lists
  // organizations; default to none so it mounts without extra setup.
  mockedAuthClient.useListOrganizations.mockReturnValue({ data: [] });

  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });

  return render(
    <QueryClientProvider client={queryClient}>
      <SessionGate>
        <p>gate child</p>
      </SessionGate>
    </QueryClientProvider>,
  );
}

function renderSignedInNotFound(
  pathname = "/documents/01a1114e-8fc5-7f28-a22c-d8bb10852eb6",
) {
  routerMocks.pathname.current = pathname;
  routerMocks.navigate.mockClear();
  mockedAuthClient.useSession.mockReturnValue({
    data: { user: { name: "Maya" } },
    isPending: false,
  });
  mockedAuthClient.useActiveOrganization.mockReturnValue({
    data: { id: "org-1", name: "Harbor Fresh" },
    isPending: false,
  });
  mockedAuthClient.useListOrganizations.mockReturnValue({ data: [] });
  // The merged OrganizationGate probes the API tenant and the member role
  // before it renders the shell; a provisioned owner reaches RootNotFound
  // inside the real AppShell.
  mockedAuthClient.useActiveMemberRole.mockReturnValue({
    data: { role: "owner" },
    isPending: false,
  });
  mockedApiClient.GET.mockResolvedValue({ data: { tenant_id: "t-1" } });
  return renderWithClient(
    <SessionGate>
      <RootNotFound />
    </SessionGate>,
  );
}

describe("SessionGate", () => {
  // Google's OAuth verification reviewer opens these two URLs without an
  // account. Bouncing them to /sign-in fails the review, and a curl of the
  // SPA shell still returns 200, so only this test catches the regression.
  it.each(["/", "/privacy"])(
    "shows %s to a signed-out visitor instead of redirecting",
    (pathname) => {
      renderSignedOutAt(pathname);

      expect(screen.getByText("policy body")).toBeInTheDocument();
      expect(routerMocks.navigate).not.toHaveBeenCalled();
    },
  );

  it("still redirects a signed-out visitor away from a protected path", () => {
    renderSignedOutAt("/suppliers");

    expect(screen.queryByText("policy body")).not.toBeInTheDocument();
    expect(routerMocks.navigate).toHaveBeenCalledWith({
      to: "/sign-in",
      search: { next: "/suppliers" },
      replace: true,
    });
  });

  it("carries search and hash in next when redirecting", () => {
    renderSignedOutAt("/negotiations/abc", "/negotiations/abc?tab=log#bottom");

    expect(screen.queryByText("policy body")).not.toBeInTheDocument();
    expect(routerMocks.navigate).toHaveBeenCalledWith({
      to: "/sign-in",
      search: { next: "/negotiations/abc?tab=log#bottom" },
      replace: true,
    });
  });

  it("renders nothing and redirects nowhere while the session is pending", () => {
    routerMocks.pathname.current = "/suppliers";
    routerMocks.href.current = "/suppliers";
    routerMocks.navigate.mockClear();
    mockedAuthClient.useSession.mockReturnValue({
      data: null,
      isPending: true,
    });

    render(
      <SessionGate>
        <p>policy body</p>
      </SessionGate>,
    );

    expect(screen.queryByText("policy body")).not.toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent("Loading");
    expect(routerMocks.navigate).not.toHaveBeenCalled();
  });
});

describe("SessionGate reload with a boot record (#770)", () => {
  beforeEach(() => {
    sessionStorage.setItem(
      "apron:boot",
      JSON.stringify({ orgId: "o1", orgName: "Harbor Fresh Foods Ltd" }),
    );
    mockedAuthClient.useListOrganizations.mockReturnValue({ data: [] });
    mockedAuthClient.useActiveMemberRole.mockReturnValue({ data: null, isPending: true });
    mockedApiClient.GET.mockReset();
  });

  it("shows the shell around a skeleton while the session is still pending", () => {
    routerMocks.pathname.current = "/suppliers";
    mockedAuthClient.useSession.mockReturnValue({ data: null, isPending: true });
    mockedAuthClient.useActiveOrganization.mockReturnValue({ data: null, isPending: true });

    renderWithClient(
      <SessionGate>
        <p>suppliers body</p>
      </SessionGate>,
    );

    expect(screen.getAllByText("Harbor Fresh Foods Ltd").length).toBeGreaterThan(0);
    expect(screen.getByRole("status", { name: "Loading" })).toBeInTheDocument();
    expect(screen.queryByText("suppliers body")).not.toBeInTheDocument();
  });

  it("keeps the page back until membership is confirmed, then renders it", () => {
    routerMocks.pathname.current = "/suppliers";
    mockedAuthClient.useSession.mockReturnValue({
      data: { user: { id: "u-1" }, session: { activeOrganizationId: "o1" } },
      isPending: false,
    });
    mockedAuthClient.useActiveOrganization.mockReturnValue({ data: null, isPending: true });
    mockedApiClient.GET.mockReturnValue(new Promise(() => undefined));

    const view = renderWithClient(
      <SessionGate>
        <p>suppliers body</p>
      </SessionGate>,
    );
    // The page may read role and tenant data, so it waits for the organization.
    expect(screen.queryByText("suppliers body")).not.toBeInTheDocument();
    expect(mockedApiClient.GET).not.toHaveBeenCalledWith("/me");

    mockedAuthClient.useActiveOrganization.mockReturnValue({
      data: { id: "o1", name: "Harbor Fresh Foods Ltd" },
      isPending: false,
    });
    view.rerender(
      <QueryClientProvider client={new QueryClient()}>
        <SessionGate>
          <p>suppliers body</p>
        </SessionGate>
      </QueryClientProvider>,
    );
    // Membership known: the page renders at once while the tenant probe runs.
    expect(screen.getByText("suppliers body")).toBeInTheDocument();
    expect(mockedApiClient.GET).toHaveBeenCalledWith("/me");
  });

  it("does not boot the shell on a sign-in page", () => {
    routerMocks.pathname.current = "/sign-in";
    mockedAuthClient.useSession.mockReturnValue({ data: null, isPending: true });

    renderWithClient(
      <SessionGate>
        <p>sign in form</p>
      </SessionGate>,
    );

    expect(screen.queryByText("sign in form")).not.toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent("Loading");
  });
});

describe("RootNotFound", () => {
  beforeEach(() => {
    document.title = "APRON";
  });

  it("not-found under a signed-in session renders exactly one nav and one banner", async () => {
    const { container } = renderSignedInNotFound();

    expect(
      await screen.findByRole("heading", { name: "Page not found" }),
    ).toBeInTheDocument();
    expect(screen.getAllByRole("navigation", { name: "Primary navigation" })).toHaveLength(1);
    expect(container.querySelectorAll("header")).toHaveLength(1);
  });

  it("not-found renders inside a single main landmark", async () => {
    const { container } = renderSignedInNotFound();

    await screen.findByRole("heading", { name: "Page not found" });
    expect(container.querySelectorAll("main")).toHaveLength(1);
  });

  it("not-found sets the page title", async () => {
    renderSignedInNotFound();

    await screen.findByRole("heading", { name: "Page not found" });
    expect(document.title).toBe("Page not found · APRON");
  });

  it("not-found links back to the Overview", async () => {
    renderSignedInNotFound();

    const link = await screen.findByRole("link", { name: "Back to Overview" });
    expect(link).toHaveAttribute("href", "/");
  });

  it("a signed-out visitor at an unknown path is still sent to sign-in", () => {
    routerMocks.pathname.current = "/no-such-page";
    routerMocks.href.current = "/no-such-page";
    routerMocks.navigate.mockClear();
    mockedAuthClient.useSession.mockReturnValue({
      data: null,
      isPending: false,
    });
    mockedAuthClient.useActiveOrganization.mockReturnValue({
      data: null,
      isPending: false,
    });
    mockedAuthClient.useListOrganizations.mockReturnValue({ data: [] });

    renderWithClient(
      <SessionGate>
        <RootNotFound />
      </SessionGate>,
    );

    expect(
      screen.queryByRole("heading", { name: "Page not found" }),
    ).not.toBeInTheDocument();
    expect(routerMocks.navigate).toHaveBeenCalledWith({
      to: "/sign-in",
      search: { next: "/no-such-page" },
      replace: true,
    });
  });
});

describe("NotProvisioned", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("lists pending invitations with Accept and accepts on click", async () => {
    const futureDate = new Date(Date.now() + 1000 * 60 * 60 * 24).toISOString();
    mockedAuthClient.organization.listUserInvitations.mockResolvedValueOnce({
      data: [
        {
          id: "inv-1",
          organizationName: "Harbor Fresh Foods",
          role: "member",
          expiresAt: futureDate,
          organizationId: "org-1",
        },
      ],
      error: null,
    });
    mockedAuthClient.organization.acceptInvitation.mockResolvedValueOnce({
      data: { invitation: { organizationId: "org-1" } },
      error: null,
    });
    mockedAuthClient.organization.setActive.mockResolvedValueOnce({});

    renderSignedInNoOrgAt("/opportunities");

    const acceptBtn = await screen.findByRole("button", {
      name: /Accept invitation to Harbor Fresh Foods/i,
    });
    expect(screen.getByTestId("pending-invitations")).toBeInTheDocument();
    expect(screen.getByTestId("not-provisioned")).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "Create organization" }),
    ).toBeInTheDocument();

    fireEvent.click(acceptBtn);

    await waitFor(() => {
      expect(
        mockedAuthClient.organization.acceptInvitation,
      ).toHaveBeenCalledWith({ invitationId: "inv-1" });
      expect(mockedAuthClient.organization.setActive).toHaveBeenCalledWith({
        organizationId: "org-1",
      });
      expect(routerMocks.navigate).toHaveBeenCalledWith({ to: "/" });
    });
  });

  it("expired invitations are not listed", async () => {
    const pastDate = new Date(Date.now() - 1000 * 60 * 60).toISOString();
    mockedAuthClient.organization.listUserInvitations.mockResolvedValueOnce({
      data: [
        {
          id: "inv-expired",
          organizationName: "Old Org",
          role: "member",
          expiresAt: pastDate,
          organizationId: "org-old",
        },
      ],
      error: null,
    });

    renderSignedInNoOrgAt("/opportunities");

    await waitFor(() => {
      expect(
        mockedAuthClient.organization.listUserInvitations,
      ).toHaveBeenCalled();
    });

    expect(
      screen.queryByRole("button", {
        name: /Accept invitation to Old Org/i,
      }),
    ).not.toBeInTheDocument();
    expect(screen.queryByTestId("pending-invitations")).not.toBeInTheDocument();
    expect(screen.getByTestId("not-provisioned")).toBeInTheDocument();
  });
});

describe("OrganizationGate", () => {
  it("an owner of an unprovisioned organization is sent to /provision", async () => {
    mockedAuthClient.useActiveOrganization.mockReturnValue({
      data: { id: "org-1", name: "Harbor" },
      isPending: false,
    });
    mockedAuthClient.useActiveMemberRole.mockReturnValue({
      data: { role: "owner" },
      isPending: false,
    });
    mockedApiClient.GET.mockRejectedValueOnce(
      new ApiError(403, "tenant_not_provisioned", "Tenant not provisioned", undefined, undefined, undefined),
    );

    renderSignedInAt("/");

    await vi.waitFor(() => {
      expect(routerMocks.navigate).toHaveBeenCalledWith({
        to: "/provision",
        replace: true,
      });
      expect(screen.queryByText("gate child")).not.toBeInTheDocument();
    });
  });

  it("a member of an unprovisioned organization sees not set up with sign-out", async () => {
    mockedAuthClient.useActiveOrganization.mockReturnValue({
      data: { id: "org-1", name: "Harbor" },
      isPending: false,
    });
    mockedAuthClient.useActiveMemberRole.mockReturnValue({
      data: { role: "member" },
      isPending: false,
    });
    mockedApiClient.GET.mockRejectedValueOnce(
      new ApiError(403, "tenant_not_provisioned", "Tenant not provisioned", undefined, undefined, undefined),
    );

    renderSignedInAt("/");

    const notSetUp = await screen.findByTestId("tenant-not-set-up");
    expect(notSetUp).toHaveTextContent("Harbor is not set up yet");
    expect(notSetUp).toHaveTextContent("Ask them to finish, then reload.");

    // Reload asks the API again instead of reloading the app.
    const probes = mockedApiClient.GET.mock.calls.length;
    mockedApiClient.GET.mockRejectedValueOnce(
      new ApiError(403, "tenant_not_provisioned", "Tenant not provisioned", undefined, undefined, undefined),
    );
    fireEvent.click(screen.getByRole("button", { name: "Reload" }));
    await waitFor(() => {
      expect(mockedApiClient.GET.mock.calls.length).toBe(probes + 1);
    });

    const signOut = screen.getByRole("button", { name: "Sign out" });
    fireEvent.click(signOut);
    expect(mockedAuthClient.signOut).toHaveBeenCalled();
  });

  it("a provisioned organization renders the app shell", async () => {
    mockedAuthClient.useActiveOrganization.mockReturnValue({
      data: { id: "org-1", name: "Harbor" },
      isPending: false,
    });
    mockedAuthClient.useActiveMemberRole.mockReturnValue({
      data: { role: "owner" },
      isPending: false,
    });
    mockedApiClient.GET.mockResolvedValueOnce({ data: { tenant_id: "t-1" } });

    renderSignedInAt("/");

    expect(await screen.findByText("gate child")).toBeInTheDocument();
    expect(
      screen.getByRole("navigation", { name: "Primary navigation" }),
    ).toBeInTheDocument();
  });

  it("/provision on a provisioned tenant redirects to /setup", async () => {
    mockedAuthClient.useActiveOrganization.mockReturnValue({
      data: { id: "org-1", name: "Harbor" },
      isPending: false,
    });
    mockedAuthClient.useActiveMemberRole.mockReturnValue({
      data: { role: "owner" },
      isPending: false,
    });
    mockedApiClient.GET.mockResolvedValueOnce({ data: { tenant_id: "t-1" } });

    renderSignedInAt("/provision");

    await vi.waitFor(() => {
      expect(routerMocks.navigate).toHaveBeenCalledWith({
        to: "/setup",
        replace: true,
      });
    });
  });

  it("/provision on an unprovisioned tenant renders for the owner", async () => {
    mockedAuthClient.useActiveOrganization.mockReturnValue({
      data: { id: "org-1", name: "Harbor" },
      isPending: false,
    });
    mockedAuthClient.useActiveMemberRole.mockReturnValue({
      data: { role: "owner" },
      isPending: false,
    });
    mockedApiClient.GET.mockRejectedValueOnce(
      new ApiError(403, "tenant_not_provisioned", "Tenant not provisioned", undefined, undefined, undefined),
    );

    renderSignedInAt("/provision");

    expect(await screen.findByText("gate child")).toBeInTheDocument();
    expect(screen.queryByRole("navigation")).not.toBeInTheDocument();
  });

  it("decides for the page about to mount, not the page being left", () => {
    // /verify moving on to /: the matches are already /'s while the location is still /verify.
    // Deciding for /verify would mount Home for a user in no organization.
    mockedAuthClient.useActiveOrganization.mockReturnValue({ data: null, isPending: false });
    mockedAuthClient.organization.listUserInvitations.mockResolvedValueOnce({ data: [], error: null });
    routerMocks.renderedPath.current = "/";

    renderSignedInAt("/verify");

    expect(screen.getByTestId("not-provisioned")).toBeInTheDocument();
  });

  it("no organization and nothing waiting offers Create organization and sign-out", async () => {
    mockedAuthClient.useActiveOrganization.mockReturnValue({
      data: null,
      isPending: false,
    });
    mockedAuthClient.organization.listUserInvitations.mockResolvedValueOnce({ data: [], error: null });

    renderSignedInAt("/");

    expect(screen.getByTestId("not-provisioned")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "You are not in an organization" })).toBeInTheDocument();
    expect(
      await screen.findByText("Ask a colleague to invite you, or create your own organization."),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "Create organization" }),
    ).toBeInTheDocument();
    const signOut = screen.getByRole("button", { name: "Sign out" });
    expect(signOut).toBeInTheDocument();
    fireEvent.click(signOut);
    expect(mockedAuthClient.signOut).toHaveBeenCalled();
  });
});
