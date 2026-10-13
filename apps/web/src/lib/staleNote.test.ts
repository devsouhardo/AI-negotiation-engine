import { describe, expect, it } from "vitest";

import { ApiError } from "@/api/client";

import { failureReason, refreshFailed } from "./staleNote";

describe("refreshFailed", () => {
  it("names what failed, why, and when the kept rows loaded, in the tenant's clock", () => {
    const updatedAt = Date.UTC(2026, 9, 12, 14, 2);
    expect(refreshFailed("suppliers", new TypeError("Failed to fetch"), updatedAt, "America/New_York")).toBe(
      "Couldn't refresh suppliers: no answer from the server. Showing what loaded at 10:02.",
    );
  });

  it("uses the API's problem title as the reason", () => {
    const error = new ApiError(503, "about:blank", "Service unavailable", undefined, undefined, undefined);
    expect(failureReason(error)).toBe("Service unavailable");
  });
});
