import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

const mockedAuthClient = vi.hoisted(() => ({
  useActiveMemberRole: vi.fn(),
  useActiveOrganization: vi.fn(),
  useSession: vi.fn(),
  signOut: vi.fn(),
}));
const routerMocks = vi.hoisted(() => ({
  navigate: vi.fn(),
  pathname: { current: "/" },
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
  useLocation: () => ({ pathname: routerMocks.pathname.current }),
  useNavigate: () => routerMocks.navigate,
}));

import { SessionGate } from "./__root";

function renderSignedOutAt(pathname: string) {
  routerMocks.pathname.current = pathname;
  routerMocks.navigate.mockClear();
  mockedAuthClient.useSession.mockReturnValue({
    data: null,
    isPending: false,
  });

  return render(
    <SessionGate>
      <p>policy body</p>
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
      replace: true,
    });
  });
});
