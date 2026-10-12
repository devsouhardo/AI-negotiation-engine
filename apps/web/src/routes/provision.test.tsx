import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

const mockedAuthClient = vi.hoisted(() => ({
  useActiveOrganization: vi.fn(),
  signOut: vi.fn(),
}));

const routerMocks = vi.hoisted(() => ({
  navigate: vi.fn(),
}));

const mockedApiClient = vi.hoisted(() => ({
  POST: vi.fn(),
}));

const mockedQueryClient = vi.hoisted(() => ({
  invalidateQueries: vi.fn(),
}));

vi.mock("better-auth/client/plugins", () => ({
  jwtClient: vi.fn(),
  organizationClient: vi.fn(),
}));

vi.mock("better-auth/react", () => ({
  createAuthClient: vi.fn(() => mockedAuthClient),
}));

vi.mock("@tanstack/react-router", () => ({
  createFileRoute: vi.fn(() => () => ({})),
  Link: ({ children, to }: { children: React.ReactNode; to: string }) => (
    <a href={to}>{children}</a>
  ),
  useNavigate: () => routerMocks.navigate,
}));

vi.mock("@/lib/apiClient", () => ({
  apiClient: mockedApiClient,
}));

vi.mock("@/lib/query", () => ({
  queryClient: mockedQueryClient,
}));

import { Provision } from "./provision";

describe("Provision", () => {
  it("created false shows a message and stays", async () => {
    mockedAuthClient.useActiveOrganization.mockReturnValue({
      data: { id: "org-1", name: "Harbor" },
      isPending: false,
    });
    mockedApiClient.POST.mockResolvedValueOnce({
      data: {
        created: false,
        name: "Harbor",
        base_currency: "EUR",
        region: "eu",
        retention_days: 90,
        slug: "harbor",
        tenant_id: "t-1",
      },
    });

    render(<Provision />);

    const submitButton = screen.getByRole("button", {
      name: "Set up organization",
    });
    fireEvent.click(submitButton);

    expect(
      await screen.findByRole("heading", { name: "Harbor is set up" }),
    ).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent(
      "Nothing was changed. Base currency EUR, region EU, data kept 90 days.",
    );
    expect(screen.getByRole("link", { name: "Open Setup" })).toHaveAttribute(
      "href",
      "/setup",
    );
    expect(routerMocks.navigate).not.toHaveBeenCalled();
  });

  it("created true goes to the app", async () => {
    routerMocks.navigate.mockClear();
    mockedQueryClient.invalidateQueries.mockClear();
    mockedAuthClient.useActiveOrganization.mockReturnValue({
      data: { id: "org-1", name: "Harbor" },
      isPending: false,
    });
    mockedApiClient.POST.mockResolvedValueOnce({
      data: {
        created: true,
        name: "Harbor",
        base_currency: "USD",
        region: "us",
        retention_days: 365,
        slug: "harbor",
        tenant_id: "t-1",
      },
    });

    render(<Provision />);

    const submitButton = screen.getByRole("button", {
      name: "Set up organization",
    });
    fireEvent.click(submitButton);

    await vi.waitFor(() => {
      expect(mockedQueryClient.invalidateQueries).toHaveBeenCalled();
      expect(routerMocks.navigate).toHaveBeenCalledWith({ to: "/" });
    });
  });

  it("offers sign-out", () => {
    mockedAuthClient.useActiveOrganization.mockReturnValue({
      data: { id: "org-1", name: "Harbor" },
      isPending: false,
    });

    render(<Provision />);

    const signOutButton = screen.getByRole("button", { name: "Sign out" });
    expect(signOutButton).toBeInTheDocument();

    fireEvent.click(signOutButton);
    expect(mockedAuthClient.signOut).toHaveBeenCalled();
  });
});
