import { isApiError } from "@/api/client";

/** Why a load failed, in words: the API's problem title, or no answer at all. */
export function failureReason(error: unknown): string {
  if (isApiError(error)) return error.title;
  return "no answer from the server";
}

/** "10:02": the tenant's clock time of a query's `dataUpdatedAt` (epoch ms). */
export function loadedClock(updatedAt: number, timezone: string | undefined): string {
  return new Intl.DateTimeFormat(undefined, {
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
    ...(timezone === undefined ? {} : { timeZone: timezone }),
  }).format(updatedAt);
}

/**
 * The red line for a refresh that failed while older rows stay on screen, e.g.
 * "Couldn't refresh suppliers: no answer from the server. Showing what loaded at 10:02."
 */
export function refreshFailed(
  what: string,
  error: unknown,
  updatedAt: number,
  timezone: string | undefined,
): string {
  return `Couldn't refresh ${what}: ${failureReason(error)}. Showing what loaded at ${loadedClock(updatedAt, timezone)}.`;
}
