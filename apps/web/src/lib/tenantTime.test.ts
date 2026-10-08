import { describe, expect, it } from "vitest";

import {
  formatTenantDate,
  formatTenantDateTime,
  formatTenantDay,
  formatTenantValue,
  tenantWeekStart,
} from "./tenantTime";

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

describe("tenant date presets near midnight in a non-UTC zone", () => {
  // 11:30 UTC on Oct 6 is 00:30 on Oct 7 in Auckland (NZDT, UTC+13).
  const LATE = "2026-10-06T11:30:00.400516Z";

  it("formatTenantDateTime shows the tenant's day and time, not the UTC slice", () => {
    expect(formatTenantDateTime(LATE, "Pacific/Auckland")).toBe("Oct 7, 2026, 12:30 AM");
    expect(formatTenantDateTime(LATE, "UTC")).toBe("Oct 6, 2026, 11:30 AM");
  });

  it("formatTenantDay shows the tenant's calendar day for a timestamp", () => {
    expect(formatTenantDay(LATE, "Pacific/Auckland")).toBe("Oct 7, 2026");
    expect(formatTenantDay(LATE, "America/Los_Angeles")).toBe("Oct 6, 2026");
  });

  it("formatTenantDay keeps a date-only value on its own calendar day in every zone", () => {
    expect(formatTenantDay("2026-03-01", "America/Los_Angeles")).toBe("Mar 1, 2026");
    expect(formatTenantDay("2026-03-01", "Pacific/Auckland")).toBe("Mar 1, 2026");
  });

  it("formatTenantValue formats ISO values and passes other values through", () => {
    expect(formatTenantValue("2026-08-27T00:00:00", "America/Los_Angeles")).toBe("Aug 27, 2026");
    expect(formatTenantValue("2026-08-27", "Pacific/Auckland")).toBe("Aug 27, 2026");
    expect(formatTenantValue("2026-10-06T11:30:00", "Pacific/Auckland")).toBe(
      "Oct 7, 2026, 12:30 AM",
    );
    expect(formatTenantValue(LATE, "Pacific/Auckland")).toBe("Oct 7, 2026, 12:30 AM");
    expect(formatTenantValue("4.86", "UTC")).toBe("4.86");
    expect(formatTenantValue(12, "UTC")).toBe("12");
  });

  it("tenantWeekStart returns the Monday of the tenant's current week", () => {
    // Tuesday Oct 6 2026 at 11:30 UTC.
    expect(tenantWeekStart(new Date(LATE), "UTC")).toBe("2026-10-05");
    // Sunday 23:30 in LA is Monday UTC: the LA week still started the previous Monday.
    expect(tenantWeekStart(new Date("2026-10-12T06:30:00Z"), "America/Los_Angeles")).toBe(
      "2026-10-05",
    );
    // Monday 00:30 in Auckland is Sunday UTC: Auckland's week starts that Monday.
    expect(tenantWeekStart(new Date("2026-10-11T11:30:00Z"), "Pacific/Auckland")).toBe(
      "2026-10-12",
    );
  });
});
