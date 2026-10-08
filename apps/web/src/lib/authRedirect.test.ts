import { describe, expect, it, vi } from "vitest";

const mockedAuthClient = vi.hoisted(() => ({
  signOut: vi.fn(),
}));

vi.mock("./auth", () => ({
  authClient: mockedAuthClient,
}));

import { ApiError } from "@/api/client";

import { handleApiError, safeNext } from "./authRedirect";

describe("safeNext", () => {
  it("accepts valid relative same-origin paths with search and hash", () => {
    expect(safeNext("/negotiations/abc")).toBe("/negotiations/abc");
    expect(safeNext("/compare?item=1#x")).toBe("/compare?item=1#x");
  });

  it("rejects non-strings, bare paths, root path, off-site urls, backslashes, and auth paths", () => {
    expect(safeNext(undefined)).toBeUndefined();
    expect(safeNext(42)).toBeUndefined();
    expect(safeNext("")).toBeUndefined();
    expect(safeNext("negotiations")).toBeUndefined();
    expect(safeNext("//evil.example/x")).toBeUndefined();
    expect(safeNext("/\\evil.example")).toBeUndefined();
    expect(safeNext("https://evil.example/")).toBeUndefined();
    expect(safeNext("javascript:alert(1)")).toBeUndefined();
    expect(safeNext("/sign-in?next=/x")).toBeUndefined();
    expect(safeNext("/verify")).toBeUndefined();
    expect(safeNext("/")).toBeUndefined();
    expect(safeNext("/negotiations\n/abc")).toBeUndefined();
  });
});

describe("handleApiError", () => {
  it("returns 403 problem details without signing out or redirecting", async () => {
    const navigate = vi.fn();
    const error = new ApiError(
      403,
      "forbidden",
      "Admin access required",
      "Only administrators can change this setting.",
      undefined,
      undefined,
    );

    const handled = await handleApiError(error, navigate);

    expect(handled).toBe(error);
    expect(handled?.title).toBe("Admin access required");
    expect(handled?.detail).toBe(
      "Only administrators can change this setting.",
    );
    expect(mockedAuthClient.signOut).not.toHaveBeenCalled();
    expect(navigate).not.toHaveBeenCalled();
  });

  it("passes the current path as next on 401", async () => {
    const navigate = vi.fn();
    window.history.replaceState({}, "", "/negotiations/abc?tab=log");

    const error = new ApiError(
      401,
      "unauthorized",
      "Unauthorized",
      undefined,
      undefined,
      undefined,
    );
    await handleApiError(error, navigate);

    expect(mockedAuthClient.signOut).toHaveBeenCalled();
    expect(navigate).toHaveBeenCalledWith("/negotiations/abc?tab=log");
  });

  it("passes no next when on a public path on 401", async () => {
    const navigate = vi.fn();
    window.history.replaceState({}, "", "/");

    const error = new ApiError(
      401,
      "unauthorized",
      "Unauthorized",
      undefined,
      undefined,
      undefined,
    );
    await handleApiError(error, navigate);

    expect(mockedAuthClient.signOut).toHaveBeenCalled();
    expect(navigate).toHaveBeenCalledWith(undefined);
  });
});
