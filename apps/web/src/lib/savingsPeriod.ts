import type { SavingsPeriodSelection } from "@/components/savings/PeriodPicker";

const MONTH = /^(\d{4})-(\d{2})$/u;

export function isMonth(value: unknown): value is string {
  if (typeof value !== "string") return false;
  const match = MONTH.exec(value);
  const month = Number(match?.[2]);
  return match !== null && month >= 1 && month <= 12;
}

/** The calendar quarter containing `now` as seen in `timeZone`, as YYYY-MM bounds. */
export function currentQuarter(
  now: Date,
  timeZone: string,
): SavingsPeriodSelection {
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone,
    year: "numeric",
    month: "2-digit",
  }).formatToParts(now);
  const year = parts.find((part) => part.type === "year")?.value ?? "";
  const month = Number(parts.find((part) => part.type === "month")?.value);
  const first = Math.floor((month - 1) / 3) * 3 + 1;
  const pad = (value: number): string => value.toString().padStart(2, "0");
  return { from: `${year}-${pad(first)}`, to: `${year}-${pad(first + 2)}` };
}

export function isInverted(period: SavingsPeriodSelection): boolean {
  return isMonth(period.from) && isMonth(period.to) && period.from > period.to;
}

/** "Q4 2026" for exactly one calendar quarter, otherwise the months themselves. */
export function periodCaption(period: SavingsPeriodSelection): string {
  const from = MONTH.exec(period.from);
  const to = MONTH.exec(period.to);
  if (from === null || to === null) return "all time";
  const start = Number(from[2]);
  if (from[1] === to[1] && start % 3 === 1 && Number(to[2]) === start + 2) {
    return `Q${((start + 2) / 3).toString()} ${from[1] ?? ""}`;
  }
  return period.from === period.to
    ? period.from
    : `${period.from} to ${period.to}`;
}

function monthBoundary(month: string, end: boolean): string | undefined {
  const match = MONTH.exec(month);
  if (match === null || !isMonth(month)) return undefined;
  if (!end) return `${month}-01`;
  // Day 0 of the next month is this month's last day, leap years included.
  const last = new Date(Date.UTC(Number(match[1]), Number(match[2]), 0));
  return `${month}-${last.getUTCDate().toString()}`;
}

/** Inclusive API date bounds for a month selection; a blank month bounds nothing. */
export function periodQuery(period: SavingsPeriodSelection): {
  from?: string;
  to?: string;
} {
  const from = monthBoundary(period.from, false);
  const to = monthBoundary(period.to, true);
  return {
    ...(from === undefined ? {} : { from }),
    ...(to === undefined ? {} : { to }),
  };
}
