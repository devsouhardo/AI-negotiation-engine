import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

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

vi.mock("@tanstack/react-router", () => ({
  createFileRoute: vi.fn(() => () => ({})),
  Link: ({ children }: { children: React.ReactNode }) => <a>{children}</a>,
  useNavigate: () => routerMocks.navigate,
}));

import { CreateOrganization } from "./create-organization";

describe("CreateOrganization", () => {
  it("offers sign-out", () => {
    render(<CreateOrganization />);

    const signOutButton = screen.getByRole("button", { name: "Sign out" });
    expect(signOutButton).toBeInTheDocument();

    fireEvent.click(signOutButton);
    expect(mockedAuthClient.signOut).toHaveBeenCalled();
  });
});
