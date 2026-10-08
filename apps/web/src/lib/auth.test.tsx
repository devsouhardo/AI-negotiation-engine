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

import {
  authError,
  authErrorCode,
  authErrorMessage,
  guardState,
  isUsedLinkError,
  MIN_PASSWORD_LENGTH,
  rateLimitMessage,
  useRole,
  validateEmail,
  validatePassword,
  validateRequired,
} from "./auth";

describe("auth helpers", () => {
  it("isUsedLinkError is true for INVALID_TOKEN and TOKEN_EXPIRED only", () => {
    expect(isUsedLinkError("INVALID_TOKEN")).toBe(true);
    expect(isUsedLinkError("TOKEN_EXPIRED")).toBe(true);
    expect(isUsedLinkError("EMAIL_NOT_VERIFIED")).toBe(false);
    expect(isUsedLinkError("invalid_token")).toBe(false);
    expect(isUsedLinkError(undefined)).toBe(false);
    expect(isUsedLinkError(null)).toBe(false);
    expect(isUsedLinkError("")).toBe(false);
  });

  it("authErrorCode reads code from a Better Auth error object", () => {
    expect(authErrorCode({ code: "INVALID_TOKEN", message: "m" })).toBe(
      "INVALID_TOKEN",
    );
    expect(authErrorCode(new Error("boom"))).toBeUndefined();
    expect(authErrorCode(null)).toBeUndefined();
    expect(authErrorCode({})).toBeUndefined();
    expect(authErrorCode({ code: 123 })).toBeUndefined();
  });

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
    expect(navigate).toHaveBeenCalledWith(undefined);
  });

  it("authErrorMessage maps Better Auth codes to sentences and never passes raw text", () => {
    const fallback = "Something went wrong. Try again.";
    const cases: Array<{ error: unknown; expected: string }> = [
      {
        error: { code: "INVALID_EMAIL_OR_PASSWORD" },
        expected: "Incorrect email or password.",
      },
      {
        error: { code: "EMAIL_NOT_VERIFIED" },
        expected: "Verify your email first. Check your inbox for the link.",
      },
      {
        error: { code: "INVALID_EMAIL" },
        expected: "Enter a valid email address, like name@company.com.",
      },
      {
        error: { code: "PASSWORD_TOO_SHORT" },
        expected: "Use at least 8 characters.",
      },
      {
        error: { code: "PASSWORD_TOO_LONG" },
        expected: "Use at most 128 characters.",
      },
      {
        error: { code: "USER_ALREADY_EXISTS" },
        expected: "An account with this email already exists. Sign in instead.",
      },
      {
        error: { code: "USER_ALREADY_EXISTS_USE_ANOTHER_EMAIL" },
        expected: "An account with this email already exists. Sign in instead.",
      },
      {
        error: { code: "INVALID_TOKEN" },
        expected: "This reset link is invalid or has expired. Request a new one.",
      },
      {
        error: { code: "TOKEN_EXPIRED" },
        expected: "This reset link is invalid or has expired. Request a new one.",
      },
      {
        error: { code: "ORGANIZATION_ALREADY_EXISTS" },
        expected:
          "An organization with this name already exists. Choose another name.",
      },
      {
        error: { code: "ORGANIZATION_SLUG_ALREADY_TAKEN" },
        expected:
          "An organization with this name already exists. Choose another name.",
      },
      {
        error: { status: 429 },
        expected: "Too many attempts. Wait a few seconds and try again.",
      },
      {
        error: {
          code: "VALIDATION_ERROR",
          message: "[body.email] invalid email",
        },
        expected: fallback,
      },
      {
        error: new Error("[body.email] x"),
        expected: fallback,
      },
      {
        error: new TypeError("Failed to fetch"),
        expected: fallback,
      },
      {
        error: { code: "UNKNOWN_CODE", message: "raw server error" },
        expected: fallback,
      },
      {
        error: null,
        expected: fallback,
      },
    ];

    for (const c of cases) {
      const message = authErrorMessage(c.error, fallback);
      expect(message).toBe(c.expected);
      expect(message).not.toContain("[");
    }
  });

  it("authError puts field codes on their field", () => {
    const fallback = "Unable to proceed.";
    expect(
      authError({ code: "PASSWORD_TOO_SHORT" }, fallback),
    ).toEqual({
      field: "password",
      message: "Use at least 8 characters.",
    });

    expect(authError({ code: "INVALID_EMAIL" }, fallback)).toEqual({
      field: "email",
      message: "Enter a valid email address, like name@company.com.",
    });

    expect(
      authError({ code: "ORGANIZATION_SLUG_ALREADY_TAKEN" }, fallback),
    ).toEqual({
      field: "name",
      message:
        "An organization with this name already exists. Choose another name.",
    });

    expect(
      authError({ code: "INVALID_EMAIL_OR_PASSWORD" }, fallback),
    ).toEqual({
      field: undefined,
      message: "Incorrect email or password.",
    });
  });

  it("validators state the password minimum", () => {
    expect(validatePassword("", { isNew: true })).toContain(
      String(MIN_PASSWORD_LENGTH),
    );
    expect(validatePassword("1234567", { isNew: true })).toBe(
      "Use at least 8 characters.",
    );
    expect(validatePassword("12345678", { isNew: true })).toBeUndefined();
    expect(validatePassword("x", { isNew: false })).toBeUndefined();
    expect(validatePassword("", { isNew: false })).toBe("Enter your password.");

    expect(validateEmail("")).toBe("Enter your email address.");
    expect(validateEmail("   ")).toBe("Enter your email address.");
    expect(validateEmail("a@b")).toBe(
      "Enter a valid email address, like name@company.com.",
    );
    expect(validateEmail("user@domain.com")).toBeUndefined();

    expect(validateRequired("", "Enter your name.")).toBe("Enter your name.");
    expect(validateRequired("   ", "Enter your name.")).toBe("Enter your name.");
    expect(validateRequired("Alice", "Enter your name.")).toBeUndefined();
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
