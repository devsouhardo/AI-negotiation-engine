import { renderHook } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

const mockedAuthClient = vi.hoisted(() => ({
  useActiveMemberRole: vi.fn(),
  useActiveOrganization: vi.fn(),
  useSession: vi.fn(),
  signOut: vi.fn(),
}));

vi.mock("better-auth/client/plugins", () => ({
  jwtClient: vi.fn(),
  organizationClient: vi.fn(),
}));
vi.mock("better-auth/react", () => ({
  createAuthClient: vi.fn(() => mockedAuthClient),
}));

import { guardState, rateLimitMessage, useRole } from "./auth";

describe("auth helpers", () => {
  it("guardState returns loading while the session is pending", () => {
    expect(
      guardState(
        { data: null, isPending: true },
        { data: null, isPending: true },
      ),
    ).toBe("loading");
  });

  it("guardState returns no-organization when signed in without an active organization", () => {
    expect(
      guardState(
        { data: { user: { id: "user-1" } }, isPending: false },
        { data: null, isPending: false },
      ),
    ).toBe("no-organization");
  });

  it("useRole maps owner and admin to admin and member to buyer", () => {
    mockedAuthClient.useActiveOrganization.mockReturnValue({
      data: { id: "org-1", name: "Harbor Fresh Foods Ltd" },
      isPending: false,
    });
    mockedAuthClient.useSession.mockReturnValue({
      data: { user: { id: "user-1" } },
      isPending: false,
    });

    mockedAuthClient.useActiveMemberRole.mockReturnValue({
      data: { role: "owner" },
      isPending: false,
    });
    expect(renderHook(() => useRole()).result.current).toBe("admin");

    mockedAuthClient.useActiveMemberRole.mockReturnValue({
      data: { role: "admin" },
      isPending: false,
    });
    expect(renderHook(() => useRole()).result.current).toBe("admin");

    mockedAuthClient.useActiveMemberRole.mockReturnValue({
      data: { role: "member" },
      isPending: false,
    });
    expect(renderHook(() => useRole()).result.current).toBe("buyer");

    mockedAuthClient.useActiveMemberRole.mockReturnValue({
      data: null,
      isPending: false,
    });
    expect(renderHook(() => useRole()).result.current).toBeUndefined();
  });

  it("401 from the API signs out and redirects to /sign-in", async () => {
    mockedAuthClient.signOut.mockResolvedValue({
      data: { success: true },
      error: null,
    });
    const navigate = vi.fn();
    const { handleApiError } = await import("./authRedirect");
    const { ApiError } = await import("@/api/client");

    await handleApiError(
      new ApiError(
        401,
        "unauthorized",
        "Unauthorized",
        undefined,
        undefined,
        undefined,
      ),
      navigate,
    );

    expect(mockedAuthClient.signOut).toHaveBeenCalledOnce();
    expect(navigate).toHaveBeenCalledWith("/sign-in");
  });

  it("rateLimitMessage shows the wait in seconds and hides a nonsense header (#669)", () => {
    expect(rateLimitMessage("7")).toBe(
      "Too many attempts. Try again in 7 seconds.",
    );
    expect(rateLimitMessage("1")).toBe(
      "Too many attempts. Try again in 1 second.",
    );
    expect(rateLimitMessage("179127785306644")).toBe(
      "Too many attempts. Try again later.",
    );
    expect(rateLimitMessage(null)).toBe("Too many attempts. Try again later.");
    expect(rateLimitMessage("abc")).toBe("Too many attempts. Try again later.");
    expect(rateLimitMessage("0")).toBe("Too many attempts. Try again later.");
    expect(rateLimitMessage("-5")).toBe("Too many attempts. Try again later.");
    expect(rateLimitMessage("3601")).toBe(
      "Too many attempts. Try again later.",
    );
  });
});
