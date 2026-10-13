import type { ReactNode } from "react";
import {
  onlineManager,
  QueryClient,
  QueryClientProvider,
  useQuery,
} from "@tanstack/react-query";
import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  createMemoryHistory,
  createRootRoute,
  createRoute,
  createRouter,
  Outlet,
  RouterProvider,
} from "@tanstack/react-router";

const mocked = vi.hoisted(() => {
  const navigate = vi.fn();
  const resetSessionToken = vi.fn();
  const organizations = [
    { id: "org-a", name: "Harbor Fresh" },
    { id: "org-b", name: "Nordic Test Co" },
  ];
  const state = {
    active: { id: "org-a", name: "Harbor Fresh" },
  };
  const authClient = {
    useSession: vi.fn<
      () => {
        data: { user: { name?: string | null; email?: string | null } } | null;
      }
    >(() => ({ data: { user: { name: "Maya" } } })),
    useActiveOrganization: vi.fn(() => ({ data: state.active })),
    useListOrganizations: vi.fn(() => ({ data: organizations })),
    organization: {
      setActive: vi.fn(
        (params: {
          organizationId: string;
        }): Promise<{ data?: unknown; error?: unknown }> => {
          const next = organizations.find((o) => o.id === params.organizationId);
          if (next) state.active = next;
          return Promise.resolve({ data: {}, error: null });
        },
      ),
    },
    signOut: vi.fn(),
  };
  return {
    navigate,
    resetSessionToken,
    organizations,
    state,
    authClient,
  };
});

vi.mock("@/lib/auth", () => ({
  authClient: mocked.authClient,
  authErrorMessage: (_error: unknown, fallback: string) => fallback,
}));
// AppShell renders real Links and reads useLocation, so keep the real router
// and override only useNavigate; that lets the organization-switch tests assert
// the post-switch navigate({ to: "/" }) while nav/accessibility tests exercise
// the real Link + useLocation behaviour.
vi.mock("@tanstack/react-router", async (importOriginal) => {
  const actual =
    await importOriginal<typeof import("@tanstack/react-router")>();
  return { ...actual, useNavigate: () => mocked.navigate };
});
vi.mock("@/lib/apiClient", () => ({
  resetSessionToken: mocked.resetSessionToken,
  // The journey sidebar's live sentences; empty answers leave them as placeholders.
  apiClient: { GET: () => Promise.resolve({ data: undefined }) },
}));

import { releaseTenantHold } from "@/lib/bootCache";

import { AppShell } from "./AppShell";

// The sidebar; the phone bar marks its own current link and is hidden on desktop.
function primaryNav(): HTMLElement {
  return screen.getByRole("navigation", { name: "Primary navigation" });
}

const PATHS = [
  "/",
  "/documents",
  "/documents/$id/map",
  "/setup",
  "/setup/email",
  "/setup/mailboxes",
  "/suppliers",
];

async function renderShellAt(
  path: string,
  options: { client?: QueryClient; page?: ReactNode } = {},
) {
  const client =
    options.client ??
    new QueryClient({
      defaultOptions: { queries: { retry: false, staleTime: 30_000 } },
    });
  const root = createRootRoute({
    component: () => (
      <AppShell>
        <Outlet />
      </AppShell>
    ),
  });
  const children = PATHS.map((p) =>
    createRoute({
      getParentRoute: () => root,
      path: p,
      component:
        p === "/" && options.page !== undefined
          ? () => <>{options.page}</>
          : () => <h1>{`page ${p}`}</h1>,
    }),
  );
  const router = createRouter({
    routeTree: root.addChildren(children),
    history: createMemoryHistory({ initialEntries: [path] }),
  });
  const result = render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router as never} />
    </QueryClientProvider>,
  );
  await screen.findByTestId("app-shell");
  return { router, client, ...result };
}

function Probe({
  fetchSuppliers,
}: {
  fetchSuppliers: () => Promise<string[]>;
}) {
  const { data = [] } = useQuery({
    queryKey: ["suppliers"],
    queryFn: () => fetchSuppliers(),
  });
  return (
    <div>
      {data.map((name) => (
        <p key={name}>{name}</p>
      ))}
    </div>
  );
}

// The gate (not rendered here) releases a switch's hold; never leave one behind for the next test.
afterEach(() => releaseTenantHold(new QueryClient(), false));

beforeEach(() => {
  mocked.navigate.mockReset();
  mocked.resetSessionToken.mockReset();
  mocked.authClient.organization.setActive.mockReset();
  mocked.authClient.organization.setActive.mockImplementation(
    ({ organizationId }: { organizationId: string }) => {
      const next = mocked.organizations.find((o) => o.id === organizationId);
      if (next) mocked.state.active = next;
      return Promise.resolve({ data: {}, error: null });
    },
  );
  mocked.state.active = { id: "org-a", name: "Harbor Fresh" };
  mocked.authClient.useSession.mockReturnValue({
    data: { user: { name: "Maya" } },
  });
});

describe("AppShell at phone width", () => {
  beforeEach(async () => {
    await renderShellAt("/");
  });

  // jsdom has no media queries, so these pin the classes that decide the
  // 390 px layout (#504): below md the sidebar is hidden behind the phone bar's More.
  it("hides the sidebar behind the phone bar's More below md and keeps it on desktop", () => {
    const more = screen.getByRole("button", { name: "More" });
    expect(more).toHaveAttribute("aria-expanded", "false");
    expect(screen.getByRole("navigation", { name: "Phone navigation" })).toHaveClass("md:hidden");
    // One way in (#786): the header has no Menu button beside More.
    expect(screen.queryByRole("button", { name: "Menu" })).not.toBeInTheDocument();

    const sidebar = screen.getByTestId("app-sidebar");
    expect(sidebar).toHaveClass("hidden", "md:block", "md:w-56");
  });

  it("opens the navigation as a full-width panel and closes it again", () => {
    const more = screen.getByRole("button", { name: "More" });
    fireEvent.click(more);

    expect(more).toHaveAttribute("aria-expanded", "true");
    const sidebar = screen.getByTestId("app-sidebar");
    expect(sidebar).not.toHaveClass("hidden");
    expect(sidebar).toHaveClass("fixed", "inset-x-0", "md:sticky");
    // Everything the bottom bar leaves out is in the panel.
    expect(within(sidebar).getByRole("link", { name: "Suppliers" })).toBeInTheDocument();
    expect(within(sidebar).getByRole("link", { name: "Policy" })).toBeInTheDocument();

    fireEvent.click(more);
    expect(screen.getByTestId("app-sidebar")).toHaveClass("hidden");
  });

  it("closes the navigation panel when a link is followed", () => {
    fireEvent.click(screen.getByRole("button", { name: "More" }));
    fireEvent.click(screen.getByRole("link", { name: /^Bring in/ }));

    expect(screen.getByTestId("app-sidebar")).toHaveClass("hidden");
    expect(screen.getByRole("button", { name: "More" })).toHaveAttribute(
      "aria-expanded",
      "false",
    );
  });

  it("lets the page column shrink so wide tables scroll inside their container", () => {
    expect(screen.getByRole("main")).toHaveClass("min-w-0");
    expect(screen.getByRole("heading", { name: "page /" })).toBeInTheDocument();
  });
});

describe("AppShell navigation and accessibility", () => {
  it("marks the current route's link with aria-current=page", async () => {
    await renderShellAt("/documents");
    const documentsLink = screen.getByRole("link", { name: /^Bring in/ });
    expect(documentsLink).toHaveAttribute("aria-current", "page");
    const suppliersLink = screen.getByRole("link", { name: "Suppliers" });
    expect(suppliersLink).not.toHaveAttribute("aria-current");
  });

  it("keeps the section link current on nested routes and exact on / and /setup", async () => {
    const { unmount: unmount1 } =
      await renderShellAt("/documents/abc/map");
    expect(screen.getByRole("link", { name: /^Bring in/ })).toHaveAttribute(
      "aria-current",
      "page",
    );
    expect(primaryNav().querySelectorAll('[aria-current="page"]')).toHaveLength(1);
    unmount1();

    const { unmount: unmount2 } =
      await renderShellAt("/setup/mailboxes");
    expect(screen.getByRole("link", { name: "Mailboxes" })).toHaveAttribute(
      "aria-current",
      "page",
    );
    expect(screen.getByRole("link", { name: "Setup" })).not.toHaveAttribute(
      "aria-current",
    );
    expect(within(primaryNav()).getByRole("link", { name: "Home" })).not.toHaveAttribute(
      "aria-current",
    );
    expect(primaryNav().querySelectorAll('[aria-current="page"]')).toHaveLength(1);
    unmount2();

    const { unmount: unmountEmail } = await renderShellAt("/setup/email");
    expect(screen.getByRole("link", { name: "Setup" })).toHaveAttribute("aria-current", "page");
    expect(primaryNav().querySelectorAll('[aria-current="page"]')).toHaveLength(1);
    unmountEmail();

    await renderShellAt("/");
    expect(within(primaryNav()).getByRole("link", { name: "Home" })).toHaveAttribute(
      "aria-current",
      "page",
    );
    expect(primaryNav().querySelectorAll('[aria-current="page"]')).toHaveLength(1);
  });

  it("navigates in place and moves focus to the page heading", async () => {
    await renderShellAt("/");
    const suppliersLink = screen.getByRole("link", { name: "Suppliers" });
    fireEvent.click(suppliersLink);
    const heading = await screen.findByRole("heading", {
      name: "page /suppliers",
    });
    await waitFor(() => expect(heading).toHaveFocus());
    expect(screen.getByRole("link", { name: "Suppliers" })).toHaveAttribute(
      "aria-current",
      "page",
    );
  });

  it("does not move focus on first render", async () => {
    await renderShellAt("/documents");
    expect(document.activeElement).toBe(document.body);
  });

  it("renders a skip link first that focuses main", async () => {
    const { container } = await renderShellAt("/");
    const firstFocusable = container.querySelector("a, button");
    expect(firstFocusable).toHaveTextContent("Skip to content");
    expect(firstFocusable).toHaveAttribute("href", "#main-content");
    if (!firstFocusable) {
      throw new Error("first focusable not found");
    }
    fireEvent.click(firstFocusable);
    const main = screen.getByRole("main");
    expect(main).toHaveFocus();
    expect(main).toHaveAttribute("id", "main-content");
  });

  it("closes the organization menu on Escape and returns focus to its button", async () => {
    await renderShellAt("/");
    const orgButton = screen.getByTestId("org-name");
    fireEvent.click(orgButton);
    expect(screen.getByText("Switch organization")).toBeInTheDocument();
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByText("Switch organization")).not.toBeInTheDocument();
    expect(orgButton).toHaveFocus();
  });

  it("closes the organization and user menus on an outside pointer down", async () => {
    await renderShellAt("/");
    const orgButton = screen.getByTestId("org-name");
    fireEvent.click(orgButton);
    expect(screen.getByText("Switch organization")).toBeInTheDocument();
    fireEvent.pointerDown(document.body);
    expect(screen.queryByText("Switch organization")).not.toBeInTheDocument();
    expect(orgButton).toHaveAttribute("aria-expanded", "false");

    const userButton = screen.getByTestId("user-menu");
    fireEvent.click(userButton);
    expect(
      screen.getByRole("menuitem", { name: "Sign out" }),
    ).toBeInTheDocument();
    fireEvent.pointerDown(document.body);
    expect(
      screen.queryByRole("menuitem", { name: "Sign out" }),
    ).not.toBeInTheDocument();
    expect(userButton).toHaveAttribute("aria-expanded", "false");
  });

  it("marks the active organization and closes the menu after choosing another", async () => {
    await renderShellAt("/");
    const orgButton = screen.getByTestId("org-name");
    fireEvent.click(orgButton);
    const switchOrg = screen.getByText("Switch organization");
    const menu = switchOrg.parentElement;
    if (!menu) {
      throw new Error("menu not found");
    }
    const harborBtn = within(menu).getByRole("button", { name: /Harbor Fresh/i });
    const nordicBtn = within(menu).getByRole("button", { name: "Nordic Test Co" });
    expect(harborBtn).toHaveAttribute("aria-current", "true");
    expect(nordicBtn).not.toHaveAttribute("aria-current");

    fireEvent.click(nordicBtn);
    await waitFor(() => {
      expect(screen.queryByText("Switch organization")).not.toBeInTheDocument();
    });
    expect(mocked.authClient.organization.setActive).toHaveBeenCalledWith({
      organizationId: "org-b",
    });
  });

  it("keeps the organization menu open with the error when switching fails", async () => {
    mocked.authClient.organization.setActive.mockResolvedValueOnce({
      error: { message: "Failed" },
    });
    await renderShellAt("/");
    const orgButton = screen.getByTestId("org-name");
    fireEvent.click(orgButton);
    const switchOrg = screen.getByText("Switch organization");
    const menu = switchOrg.parentElement;
    if (!menu) {
      throw new Error("menu not found");
    }
    const nordicBtn = within(menu).getByRole("button", { name: "Nordic Test Co" });
    fireEvent.click(nordicBtn);
    await waitFor(() => {
      expect(
        screen.getByText("Unable to switch organization"),
      ).toBeInTheDocument();
    });
    expect(screen.getByText("Switch organization")).toBeInTheDocument();
  });

  it("closes the user menu on Escape", async () => {
    await renderShellAt("/");
    const userButton = screen.getByTestId("user-menu");
    fireEvent.click(userButton);
    expect(
      screen.getByRole("menuitem", { name: "Sign out" }),
    ).toBeInTheDocument();
    fireEvent.keyDown(document, { key: "Escape" });
    expect(
      screen.queryByRole("menuitem", { name: "Sign out" }),
    ).not.toBeInTheDocument();
    expect(userButton).toHaveFocus();
  });
});

describe("organization switch", () => {
  it("after switching, no query from the previous org renders", async () => {
    const client = new QueryClient({
      defaultOptions: { queries: { retry: false, staleTime: 30_000 } },
    });
    const fetchSuppliers = vi.fn(() => {
      return Promise.resolve(
        mocked.state.active.id === "org-a" ? ["Apex Packaging"] : [],
      );
    });

    await renderShellAt("/", {
      client,
      page: <Probe fetchSuppliers={fetchSuppliers} />,
    });

    expect(await screen.findByText("Apex Packaging")).toBeInTheDocument();
    expect(fetchSuppliers).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByTestId("org-name"));
    fireEvent.click(screen.getByRole("button", { name: "Nordic Test Co" }));

    await waitFor(() => {
      expect(screen.queryByText("Apex Packaging")).toBeNull();
    });
    expect(mocked.navigate).toHaveBeenCalledWith({ to: "/" });
    expect(mocked.resetSessionToken).toHaveBeenCalledTimes(1);
    // The cleared cache empties the page; the refetch waits for the gate to confirm the new tenant.
    expect(onlineManager.isOnline()).toBe(false);
    expect(fetchSuppliers).toHaveBeenCalledTimes(1);
    await act(() => releaseTenantHold(client, false));
    await waitFor(() => {
      expect(fetchSuppliers).toHaveBeenCalledTimes(2);
    });

    const resetOrder = mocked.resetSessionToken.mock.invocationCallOrder[0];
    const secondFetchOrder = fetchSuppliers.mock.invocationCallOrder[1];
    expect(typeof resetOrder).toBe("number");
    expect(typeof secondFetchOrder).toBe("number");
    if (resetOrder !== undefined && secondFetchOrder !== undefined) {
      expect(resetOrder).toBeLessThan(secondFetchOrder);
    }
  });

  it("marks the active organization in the menu", async () => {
    await renderShellAt("/");
    fireEvent.click(screen.getByTestId("org-name"));

    const menu = screen.getByText("Switch organization").parentElement;
    expect(menu).not.toBeNull();
    if (!menu) throw new Error("menu not found");

    const activeBtn = within(menu).getByRole("button", {
      name: /Harbor Fresh/i,
    });
    expect(activeBtn).toHaveAttribute("aria-current", "true");
    expect(activeBtn).toHaveTextContent("Active");

    const inactiveBtn = within(menu).getByRole("button", {
      name: "Nordic Test Co",
    });
    expect(inactiveBtn).not.toHaveAttribute("aria-current");
    expect(inactiveBtn).not.toHaveTextContent("Active");
  });

  it("keeps the cache when the current organization is picked again", async () => {
    const client = new QueryClient({
      defaultOptions: { queries: { retry: false, staleTime: 30_000 } },
    });
    const fetchSuppliers = vi.fn(() => Promise.resolve(["Apex Packaging"]));

    await renderShellAt("/", {
      client,
      page: <Probe fetchSuppliers={fetchSuppliers} />,
    });
    expect(await screen.findByText("Apex Packaging")).toBeInTheDocument();

    fireEvent.click(screen.getByTestId("org-name"));
    const menu = screen.getByText("Switch organization").parentElement;
    expect(menu).not.toBeNull();
    if (!menu) throw new Error("menu not found");

    const activeBtn = within(menu).getByRole("button", {
      name: /Harbor Fresh/i,
    });
    fireEvent.click(activeBtn);

    expect(mocked.authClient.organization.setActive).not.toHaveBeenCalled();
    expect(mocked.resetSessionToken).not.toHaveBeenCalled();
    expect(screen.getByText("Apex Packaging")).toBeInTheDocument();
    expect(screen.queryByText("Switch organization")).toBeNull();
  });

  it("keeps the previous view and shows the error when the switch fails", async () => {
    mocked.authClient.organization.setActive.mockResolvedValueOnce({
      error: { message: "nope" },
    });
    const client = new QueryClient({
      defaultOptions: { queries: { retry: false, staleTime: 30_000 } },
    });
    const fetchSuppliers = vi.fn(() => Promise.resolve(["Apex Packaging"]));

    await renderShellAt("/", {
      client,
      page: <Probe fetchSuppliers={fetchSuppliers} />,
    });
    expect(await screen.findByText("Apex Packaging")).toBeInTheDocument();

    fireEvent.click(screen.getByTestId("org-name"));
    fireEvent.click(screen.getByRole("button", { name: "Nordic Test Co" }));

    expect(
      await screen.findByText("Unable to switch organization"),
    ).toBeInTheDocument();
    expect(screen.getByText("Apex Packaging")).toBeInTheDocument();
    expect(mocked.navigate).not.toHaveBeenCalled();
    expect(mocked.resetSessionToken).not.toHaveBeenCalled();
  });
});

describe("user menu", () => {
  it("falls back to email when name is empty (#657)", async () => {
    mocked.authClient.useSession.mockReturnValue({
      data: { user: { name: "", email: "owner@harbor.test" } },
    });
    await renderShellAt("/");

    expect(screen.getByTestId("user-menu")).toHaveTextContent(
      "owner@harbor.test",
    );
    expect(
      screen.getByRole("button", { name: "Account menu: owner@harbor.test" }),
    ).toBeInTheDocument();
  });

  it("falls back to email when name is undefined", async () => {
    mocked.authClient.useSession.mockReturnValue({
      data: { user: { email: "owner@harbor.test" } },
    });
    await renderShellAt("/");

    expect(
      screen.getByRole("button", { name: "Account menu: owner@harbor.test" }),
    ).toBeInTheDocument();
  });

  it("shows name and sets aria-label when name is present", async () => {
    mocked.authClient.useSession.mockReturnValue({
      data: { user: { name: "Maya", email: "maya@harbor.test" } },
    });
    await renderShellAt("/");

    expect(screen.getByTestId("user-menu")).toHaveTextContent("Maya");
    expect(
      screen.getByRole("button", { name: "Account menu: Maya" }),
    ).toBeInTheDocument();
  });

  it("shows Account when there is no user session", async () => {
    mocked.authClient.useSession.mockReturnValue({ data: null });
    await renderShellAt("/");

    expect(screen.getByTestId("user-menu")).toHaveTextContent("Account");
    expect(
      screen.getByRole("button", { name: "Account menu: Account" }),
    ).toBeInTheDocument();
  });
});
