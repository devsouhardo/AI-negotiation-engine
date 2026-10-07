import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  createMemoryHistory,
  createRootRoute,
  createRoute,
  createRouter,
  Outlet,
  RouterProvider,
} from "@tanstack/react-router";

const mockedAuthClient = vi.hoisted(() => ({
  useSession: vi.fn(() => ({ data: { user: { name: "Maya" } } })),
  useActiveOrganization: vi.fn(() => ({
    data: { id: "org-1", name: "Harbor Fresh" },
  })),
  useListOrganizations: vi.fn(() => ({
    data: [
      { id: "org-1", name: "Harbor Fresh" },
      { id: "org-2", name: "Nordic Test Co" },
    ],
  })),
  organization: {
    setActive: vi.fn(() => Promise.resolve({ data: {}, error: null })),
  },
  signOut: vi.fn(),
}));

vi.mock("@/lib/auth", () => ({
  authClient: mockedAuthClient,
  authErrorMessage: (_error: unknown, fallback: string) => fallback,
}));

import { AppShell } from "./AppShell";

const PATHS = [
  "/",
  "/documents",
  "/documents/$id/map",
  "/setup",
  "/setup/mailboxes",
  "/suppliers",
];

async function renderShellAt(path: string) {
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
      component: () => <h1>{`page ${p}`}</h1>,
    }),
  );
  const router = createRouter({
    routeTree: root.addChildren(children),
    history: createMemoryHistory({ initialEntries: [path] }),
  });
  const result = render(<RouterProvider router={router as never} />);
  await screen.findByTestId("app-shell");
  return { router, ...result };
}

describe("AppShell at phone width", () => {
  beforeEach(async () => {
    await renderShellAt("/");
  });

  // jsdom has no media queries, so these pin the classes that decide the
  // 390 px layout (#504): below md the sidebar is hidden behind a Menu toggle.
  it("hides the sidebar behind a Menu button below md and keeps it on desktop", () => {
    const menu = screen.getByRole("button", { name: "Menu" });
    expect(menu).toHaveAttribute("aria-expanded", "false");
    expect(menu).toHaveClass("md:hidden");

    const sidebar = screen.getByTestId("app-sidebar");
    expect(sidebar).toHaveClass("hidden", "md:block", "md:w-56");
  });

  it("opens the navigation as a full-width panel and closes it again", () => {
    fireEvent.click(screen.getByRole("button", { name: "Menu" }));

    const close = screen.getByRole("button", { name: "Close" });
    expect(close).toHaveAttribute("aria-expanded", "true");
    const sidebar = screen.getByTestId("app-sidebar");
    expect(sidebar).not.toHaveClass("hidden");
    expect(sidebar).toHaveClass("fixed", "inset-x-0", "md:static");

    fireEvent.click(close);
    expect(screen.getByTestId("app-sidebar")).toHaveClass("hidden");
  });

  it("closes the navigation panel when a link is followed", () => {
    fireEvent.click(screen.getByRole("button", { name: "Menu" }));
    fireEvent.click(screen.getByRole("link", { name: "Documents" }));

    expect(screen.getByTestId("app-sidebar")).toHaveClass("hidden");
    expect(screen.getByRole("button", { name: "Menu" })).toHaveAttribute(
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
    const documentsLink = screen.getByRole("link", { name: "Documents" });
    expect(documentsLink).toHaveAttribute("aria-current", "page");
    expect(documentsLink).toHaveClass("text-fg");
    const suppliersLink = screen.getByRole("link", { name: "Suppliers" });
    expect(suppliersLink).not.toHaveAttribute("aria-current");
  });

  it("keeps the section link current on nested routes and exact on / and /setup", async () => {
    const { unmount: unmount1, container: container1 } =
      await renderShellAt("/documents/abc/map");
    expect(screen.getByRole("link", { name: "Documents" })).toHaveAttribute(
      "aria-current",
      "page",
    );
    expect(container1.querySelectorAll('[aria-current="page"]')).toHaveLength(1);
    unmount1();

    const { unmount: unmount2, container: container2 } =
      await renderShellAt("/setup/mailboxes");
    expect(screen.getByRole("link", { name: "Mailboxes" })).toHaveAttribute(
      "aria-current",
      "page",
    );
    expect(screen.getByRole("link", { name: "Setup" })).not.toHaveAttribute(
      "aria-current",
    );
    expect(screen.getByRole("link", { name: "Overview" })).not.toHaveAttribute(
      "aria-current",
    );
    expect(container2.querySelectorAll('[aria-current="page"]')).toHaveLength(1);
    unmount2();

    const { container: container3 } = await renderShellAt("/");
    expect(screen.getByRole("link", { name: "Overview" })).toHaveAttribute(
      "aria-current",
      "page",
    );
    expect(container3.querySelectorAll('[aria-current="page"]')).toHaveLength(1);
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
    const harborBtn = within(menu).getByRole("button", { name: "Harbor Fresh" });
    const nordicBtn = within(menu).getByRole("button", { name: "Nordic Test Co" });
    expect(harborBtn).toHaveAttribute("aria-current", "true");
    expect(nordicBtn).not.toHaveAttribute("aria-current");

    fireEvent.click(nordicBtn);
    await waitFor(() => {
      expect(screen.queryByText("Switch organization")).not.toBeInTheDocument();
    });
    expect(mockedAuthClient.organization.setActive).toHaveBeenCalledWith({
      organizationId: "org-2",
    });
  });

  it("keeps the organization menu open with the error when switching fails", async () => {
    mockedAuthClient.organization.setActive.mockResolvedValueOnce({
      error: { message: "Failed" },
    } as never);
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
