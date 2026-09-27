import { describe, expect, it } from "vitest";

import { formatTenantDate } from "./tenantTime";

const FIXED = "2026-06-15T05:30:00.000Z";

describe("formatTenantDate", () => {
  it("formats in the given IANA timezone", () => {
    expect(formatTenantDate(FIXED, "UTC")).toBe("Jun 15, 2026, 5:30 AM");
    expect(formatTenantDate(FIXED, "Pacific/Kiritimati")).toBe("Jun 15, 2026, 7:30 PM");
    expect(formatTenantDate(FIXED, "America/Los_Angeles")).toBe("Jun 14, 2026, 10:30 PM");
  });

  it("falls back to the environment default when no timezone is known yet", () => {
    expect(formatTenantDate(FIXED, undefined)).toBe(
      new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" }).format(
        new Date(FIXED),
      ),
    );
  });

  it("returns the raw value for an unparseable date instead of throwing", () => {
    expect(formatTenantDate("not-a-date", "UTC")).toBe("not-a-date");
  });
});
