import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const mockedAuthClient = vi.hoisted(() => ({
  useSession: vi.fn(() => ({ data: { user: { name: "Maya" } } })),
  useActiveOrganization: vi.fn(() => ({ data: { name: "Harbor Fresh" } })),
  useListOrganizations: vi.fn(() => ({ data: [] })),
  organization: { setActive: vi.fn() },
  signOut: vi.fn(),
}));

vi.mock("@/lib/auth", () => ({
  authClient: mockedAuthClient,
  authErrorMessage: (_error: unknown, fallback: string) => fallback,
}));
vi.mock("@tanstack/react-router", () => ({
  useNavigate: () => vi.fn(),
}));

import { AppShell } from "./AppShell";

function renderShell() {
  return render(
    <AppShell>
      <p>page body</p>
    </AppShell>,
  );
}

describe("AppShell at phone width", () => {
  beforeEach(() => {
    renderShell();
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
    expect(screen.getByText("page body")).toBeInTheDocument();
  });
});
