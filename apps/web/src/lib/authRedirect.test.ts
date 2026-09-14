import { describe, expect, it, vi } from "vitest";

const mockedAuthClient = vi.hoisted(() => ({
  signOut: vi.fn(),
}));

vi.mock("./auth", () => ({
  authClient: mockedAuthClient,
}));

import { ApiError } from "@/api/client";

import { handleApiError } from "./authRedirect";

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
});
