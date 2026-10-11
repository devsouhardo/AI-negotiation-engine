import { useQuery } from "@tanstack/react-query";

import { apiClient } from "@/lib/apiClient";

export function useTenantTimezone(): string | undefined {
  const query = useQuery({
    queryKey: ["settings-display"],
    queryFn: async () => {
      const { data } = await apiClient.GET("/settings/display");
      if (!data) throw new Error("No display settings returned");
      return data;
    },
    // Timezone changes rarely; avoid a refetch storm across every date cell on a page.
    staleTime: 5 * 60 * 1000,
  });
  return query.data?.timezone;
}

export function formatTenantDate(
  value: string,
  timezone: string | undefined,
  options: Intl.DateTimeFormatOptions = { dateStyle: "medium", timeStyle: "short" },
): string {
  const date = new Date(value);
  if (Number.isNaN(date.valueOf())) return value;
  const withZone = timezone === undefined ? options : { ...options, timeZone: timezone };
  return new Intl.DateTimeFormat(undefined, withZone).format(date);
}

/** Preset: clock time with seconds in the tenant timezone, e.g. "10:02:11", for step timelines. */
export function formatTenantClock(value: string, timezone: string | undefined): string {
  return formatTenantDate(value, timezone, {
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hourCycle: "h23",
  });
}

const DATE_ONLY = /^\d{4}-\d{2}-\d{2}$/;

/** Preset: date and time in the tenant timezone, e.g. "Oct 7, 2026, 12:30 AM". */
export function formatTenantDateTime(value: string, timezone: string | undefined): string {
  return formatTenantDate(value, timezone, { dateStyle: "medium", timeStyle: "short" });
}

/**
 * Preset: calendar day, e.g. "Oct 7, 2026". A timestamp shows the tenant's day; a
 * date-only value ("2026-03-01") is already a calendar day and is never shifted.
 */
export function formatTenantDay(value: string, timezone: string | undefined): string {
  if (DATE_ONLY.test(value)) {
    return formatTenantDate(`${value}T00:00:00Z`, "UTC", { dateStyle: "medium" });
  }
  return formatTenantDate(value, timezone, { dateStyle: "medium" });
}

const ISO_DATETIME = /^(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2}:\d{2})(\.\d+)?(Z|[+-]\d{2}:\d{2})?$/;

/**
 * Formats a loose value (e.g. a firewall source fact) for display: an ISO date or
 * timestamp goes through the presets, anything else is returned as text. A naive
 * midnight ("2026-08-27T00:00:00") is a calendar day serialized from a date column.
 */
export function formatTenantValue(value: unknown, timezone: string | undefined): string {
  if (typeof value !== "string") return String(value);
  if (DATE_ONLY.test(value)) return formatTenantDay(value, timezone);
  const match = ISO_DATETIME.exec(value);
  if (match === null) return value;
  const [, day = "", time, , zone] = match;
  if (zone === undefined) {
    if (time === "00:00:00") return formatTenantDay(day, timezone);
    // A naive timestamp from the API is UTC.
    return formatTenantDateTime(`${value}Z`, timezone);
  }
  return formatTenantDateTime(value, timezone);
}

const WEEKDAY_INDEX: Record<string, number> = {
  Mon: 0,
  Tue: 1,
  Wed: 2,
  Thu: 3,
  Fri: 4,
  Sat: 5,
  Sun: 6,
};

/** The Monday (YYYY-MM-DD) of the week containing `now` in the tenant timezone. */
export function tenantWeekStart(now: Date, timezone: string | undefined): string {
  const parts = new Intl.DateTimeFormat("en-US", {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    weekday: "short",
    ...(timezone === undefined ? {} : { timeZone: timezone }),
  }).formatToParts(now);
  const part = (type: Intl.DateTimeFormatPartTypes): string =>
    parts.find((entry) => entry.type === type)?.value ?? "";
  const monday = new Date(
    Date.UTC(Number(part("year")), Number(part("month")) - 1, Number(part("day"))),
  );
  monday.setUTCDate(monday.getUTCDate() - (WEEKDAY_INDEX[part("weekday")] ?? 0));
  // Date-only key built from UTC parts; not a timestamp slice.
  return [
    String(monday.getUTCFullYear()),
    String(monday.getUTCMonth() + 1).padStart(2, "0"),
    String(monday.getUTCDate()).padStart(2, "0"),
  ].join("-");
}
