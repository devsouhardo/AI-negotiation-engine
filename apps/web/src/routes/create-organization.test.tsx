import { onlineManager } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

const mockedAuthClient = vi.hoisted(() => ({
  organization: {
    create: vi.fn(),
    setActive: vi.fn(),
  },
  getSession: vi.fn(),
  hydrateSession: vi.fn(),
  signOut: vi.fn(),
}));

const routerMocks = vi.hoisted(() => ({
  navigate: vi.fn(),
}));

vi.mock("better-auth/client/plugins", () => ({
  jwtClient: vi.fn(),
  organizationClient: vi.fn(),
}));

vi.mock("better-auth/react", () => ({
  createAuthClient: vi.fn(() => mockedAuthClient),
}));

vi.mock("@/lib/apiClient", () => ({ resetSessionToken: vi.fn() }));

vi.mock("@tanstack/react-router", () => ({
  createFileRoute: vi.fn(() => () => ({})),
  Link: ({ children }: { children: React.ReactNode }) => <a>{children}</a>,
  useNavigate: () => routerMocks.navigate,
}));

import { releaseTenantHold } from "@/lib/bootCache";
import { queryClient } from "@/lib/query";

import { CreateOrganization } from "./create-organization";

afterEach(() => releaseTenantHold(queryClient, true));

describe("CreateOrganization", () => {
  it("offers sign-out", () => {
    render(<CreateOrganization />);

    const signOutButton = screen.getByRole("button", { name: "Sign out" });
    expect(signOutButton).toBeInTheDocument();

    fireEvent.click(signOutButton);
    expect(mockedAuthClient.signOut).toHaveBeenCalled();
  });

  // A tab that showed another organization still caches its tenant status; the gate must not
  // render that organization's shell with the new organization's token.
  it("switches to the new organization with every query held and the previous tenant forgotten", async () => {
    queryClient.setQueryData(["tenant-status", "org-a"], "provisioned");
    mockedAuthClient.organization.create.mockResolvedValueOnce({ data: { id: "org-b" }, error: null });
    mockedAuthClient.organization.setActive.mockResolvedValueOnce({ data: {}, error: null });
    mockedAuthClient.getSession.mockResolvedValueOnce({ data: null });
    render(<CreateOrganization />);

    fireEvent.change(screen.getByLabelText("Organization name"), { target: { value: "Nordic" } });
    fireEvent.click(screen.getByRole("button", { name: "Create organization" }));

    await waitFor(() => {
      expect(routerMocks.navigate).toHaveBeenCalledWith({ to: "/provision" });
    });
    expect(mockedAuthClient.organization.setActive).toHaveBeenCalledWith({ organizationId: "org-b" });
    expect(queryClient.getQueryData(["tenant-status", "org-a"])).toBeUndefined();
    expect(onlineManager.isOnline()).toBe(false);
  });
});
