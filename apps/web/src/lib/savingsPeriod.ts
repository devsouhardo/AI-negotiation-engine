import type { SavingsPeriodSelection } from "@/components/savings/PeriodPicker";

const MONTH = /^(\d{4})-(\d{2})$/u;
const MONTH_NAMES = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

export function isMonth(value: unknown): value is string {
  if (typeof value !== "string") return false;
  const match = MONTH.exec(value);
  const month = Number(match?.[2]);
  return match !== null && month >= 1 && month <= 12;
}

/** The [year, month] of `now` as seen in `timeZone`. */
function yearMonth(now: Date, timeZone: string): [number, number] {
  const parts = new Intl.DateTimeFormat("en-CA", { timeZone, year: "numeric", month: "2-digit" }).formatToParts(now);
  const part = (type: string): number => Number(parts.find((one) => one.type === type)?.value);
  return [part("year"), part("month")];
}

const pad = (value: number): string => value.toString().padStart(2, "0");

function quarter(year: number, first: number): SavingsPeriodSelection {
  return { from: `${String(year)}-${pad(first)}`, to: `${String(year)}-${pad(first + 2)}` };
}

/** The calendar quarter containing `now` as seen in `timeZone`, as YYYY-MM bounds. */
export function currentQuarter(now: Date, timeZone: string): SavingsPeriodSelection {
  const [year, month] = yearMonth(now, timeZone);
  return quarter(year, Math.floor((month - 1) / 3) * 3 + 1);
}

export type PeriodPreset = {
  id: "last-quarter" | "this-quarter" | "this-year";
  label: string;
  period: SavingsPeriodSelection;
};

/** The period buttons beside the month pickers, in the tenant's calendar. */
export function periodPresets(now: Date, timeZone: string): PeriodPreset[] {
  const [year, month] = yearMonth(now, timeZone);
  const first = Math.floor((month - 1) / 3) * 3 + 1;
  return [
    { id: "last-quarter", label: "Last quarter", period: first === 1 ? quarter(year - 1, 10) : quarter(year, first - 3) },
    { id: "this-quarter", label: "This quarter", period: quarter(year, first) },
    { id: "this-year", label: "This year", period: { from: `${String(year)}-01`, to: `${String(year)}-12` } },
  ];
}

export function isInverted(period: SavingsPeriodSelection): boolean {
  return isMonth(period.from) && isMonth(period.to) && period.from > period.to;
}

const monthName = (month: string): string => MONTH_NAMES[Number(month.slice(5)) - 1] ?? month;
const monthLabel = (month: string): string => `${monthName(month)} ${month.slice(0, 4)}`;

/** "Oct to Dec 2026", "Nov 2025 to Feb 2026", "Oct 2026", "from Oct 2026" or "all time". */
export function periodCaption(period: SavingsPeriodSelection, joiner = "to"): string {
  const from = isMonth(period.from) ? period.from : null;
  const to = isMonth(period.to) ? period.to : null;
  if (from !== null && to !== null) {
    if (from === to) return monthLabel(from);
    if (from.slice(0, 4) === to.slice(0, 4)) return `${monthName(from)} ${joiner} ${monthLabel(to)}`;
    return `${monthLabel(from)} ${joiner} ${monthLabel(to)}`;
  }
  if (from !== null) return `from ${monthLabel(from)}`;
  if (to !== null) return `up to ${monthLabel(to)}`;
  return "all time";
}

/** The title of a period with no savings in it: "Nothing between Jan and Mar 2026." */
export function nothingIn(period: SavingsPeriodSelection): string {
  const bounded = isMonth(period.from) && isMonth(period.to);
  if (bounded && period.from !== period.to) return `Nothing between ${periodCaption(period, "and")}.`;
  return bounded ? `Nothing in ${periodCaption(period)}.` : `Nothing ${periodCaption(period)}.`;
}

/** The months an API period ("2026-07-01" to "2026-09-30") covers; an open bound stays blank. */
export function monthsOf(period: { from?: string | null; to?: string | null }): SavingsPeriodSelection {
  return { from: period.from?.slice(0, 7) ?? "", to: period.to?.slice(0, 7) ?? "" };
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
