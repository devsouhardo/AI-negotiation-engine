import { Link } from "@tanstack/react-router";
import type { ReactElement } from "react";

import type { components } from "@/api/types";
import { StatusDot } from "@/components/ui/status";
import { formatMoney, formatNumber, formatPrice } from "@/lib/format";

import {
  isBest,
  isZero,
  normalizationSteps,
  rowStatus,
  type CheckKind,
} from "./words";

type Comparison = components["schemas"]["Comparison"];
type CompareRow = components["schemas"]["CompareRow"];

export type CompareTableProps = {
  comparison: Comparison;
  normalized: boolean;
  baseUnit: string;
  /** The /review search "Answer in Check" opens for a row blocked on a question of this kind. */
  checkSearch: (kind: CheckKind) => { id?: string };
};

/** `48.000 / box of 100`, with the quote's currency when it is not the comparison's. */
function asQuoted(row: CompareRow, currency: string): string {
  const raw = row.raw;
  const pack =
    raw.pack_qty_claimed === null
      ? ""
      : ` of ${formatNumber(raw.pack_qty_claimed)}`;
  const ccy = raw.currency === currency ? "" : ` ${raw.currency}`;
  return `${formatPrice(raw.quoted_price)}${ccy} / ${raw.quoted_unit}${pack}`;
}

// ponytail: bar geometry only. Number() turns the API's decimal strings into
// positions on a track; the numbers printed beside the bars are the strings themselves.
// The axis starts below the cheapest price (as in the approved mock) so a few percent
// of difference is visible; widths never reach the screen as numbers.
function barScale(comparison: Comparison): (value: string) => number {
  const values = [
    comparison.baseline?.price,
    ...comparison.rows.map((row) =>
      row.status === "comparable"
        ? row.normalized?.landed_unit_price
        : undefined,
    ),
  ]
    .filter((value): value is string => value !== undefined)
    .map(Number);
  const low = Math.min(...values) * 0.8;
  const high = Math.max(...values) * 1.1;
  return (value) =>
    high > low ? ((Number(value) - low) / (high - low)) * 100 : 50;
}

function Bar({
  width,
  baseline,
  best,
  baselineLabel,
}: {
  width: number | null;
  baseline: number | null;
  best: boolean;
  baselineLabel: string | null;
}): ReactElement {
  return (
    <div
      aria-hidden="true"
      className={`relative h-[18px] w-full max-w-[300px] flex-1 rounded ${width === null ? "bg-[repeating-linear-gradient(90deg,#141414_0_6px,#0b0b0b_6px_12px)]" : "bg-[#0c0c0c]"}`}
    >
      {width === null ? null : (
        <span
          className={`absolute bottom-1 left-0 top-1 rounded-[3px] transition-[width] duration-300 ease-soft ${best ? "bg-ok" : "bg-[#6d6d6d]"}`}
          style={{ width: `${width.toString()}%` }}
        />
      )}
      {baseline === null ? null : (
        <span
          className="absolute -bottom-[3px] -top-[3px] w-px bg-fg/55"
          style={{ left: `${baseline.toString()}%` }}
        >
          {baselineLabel === null ? null : (
            <span className="absolute -top-3.5 left-0 -translate-x-1/2 whitespace-nowrap font-mono text-[9.5px] text-dim">
              {baselineLabel}
            </span>
          )}
        </span>
      )}
    </div>
  );
}

/** The normalization chain as chips: as quoted, ex tax per base unit, + freight, - discount. */
export function Steps({
  row,
  currency,
  baseUnit,
}: {
  row: CompareRow;
  currency: string;
  baseUnit: string;
}): ReactElement | null {
  const steps = normalizationSteps(row, currency, baseUnit);
  if (steps.length < 2) return null;
  return (
    <ol
      aria-label={`How ${row.supplier.name}'s price was normalized`}
      className="mt-1.5 flex flex-wrap items-center gap-1.5 font-mono text-[11px] text-mut"
    >
      {steps.map((step, index) => (
        <li key={step} className="flex items-center gap-1.5">
          {index > 0 ? (
            <span aria-hidden="true" className="text-dim">
              →
            </span>
          ) : null}
          <span className="rounded-md border border-line px-1.5 py-0.5">
            {step}
          </span>
        </li>
      ))}
    </ol>
  );
}

function LandedCell({
  row,
  comparison,
  baseUnit,
  scale,
  first,
}: {
  row: CompareRow;
  comparison: Comparison;
  baseUnit: string;
  scale: (value: string) => number;
  first: boolean;
}): ReactElement {
  const best = isBest(row, comparison);
  const baseline = comparison.baseline;
  const landed =
    row.status === "comparable" ? row.normalized?.landed_unit_price : undefined;
  if (landed === undefined || baseline === null) {
    return (
      <Bar width={null} baseline={null} best={false} baselineLabel={null} />
    );
  }
  const name = row.supplier.name;
  return (
    <>
      <div className="flex items-center gap-3">
        <Bar
          width={scale(landed)}
          baseline={scale(baseline.price)}
          best={best}
          baselineLabel={
            first ? `baseline ${formatPrice(baseline.price)}` : null
          }
        />
        <span className="w-16 shrink-0 font-mono text-[11px] leading-tight tabular-nums">
          <span
            className="block"
            data-testid={best ? "best-landed-price" : `landed-${name}`}
          >
            {formatPrice(landed)}
          </span>
          <span
            className={`block ${best ? "text-ok" : "text-mut"}`}
            data-testid={`delta-${name}`}
          >
            {row.delta_pct === null ? "" : `${formatNumber(row.delta_pct)}%`}
          </span>
        </span>
      </div>
      <Steps row={row} currency={comparison.currency} baseUnit={baseUnit} />
    </>
  );
}

function RawCell({
  row,
  currency,
}: {
  row: CompareRow;
  currency: string;
}): ReactElement {
  const name = row.supplier.name;
  if (row.status !== "comparable") {
    return <span className="text-dim">not comparable</span>;
  }
  return (
    <span className="font-mono text-[11px] tabular-nums">
      <span className="block" data-testid={`naive-number-${name}`}>
        {formatPrice(row.naive_number)}
      </span>
      <span
        className={`block ${isZero(row.naive_saving) ? "text-mut" : "text-bad"}`}
        data-testid={`naive-saving-${name}`}
      >
        {formatMoney(row.naive_saving, currency)} claimed
      </span>
    </span>
  );
}

/** One row per quote: what was quoted, its landed price against the baseline, and what it means. */
export function CompareTable({
  comparison,
  normalized,
  baseUnit,
  checkSearch,
}: CompareTableProps): ReactElement {
  const scale = barScale(comparison);
  const firstBar = comparison.rows.findIndex(
    (row) => row.status === "comparable" && row.normalized !== null,
  );
  const cell = "py-3 align-middle max-sm:block max-sm:py-1";
  return (
    // Wide screens scroll sideways inside this box (#504); phones stack each row instead.
    <div className="mt-3 overflow-x-auto" tabIndex={0} aria-label="Quotes">
      <table
        data-testid="compare-table"
        className="w-full border-collapse text-xs max-sm:block"
      >
        <thead className="max-sm:hidden">
          <tr className="border-b border-line text-left text-[11px] text-dim">
            <th className="w-[24%] py-2 pr-4 font-medium">Supplier</th>
            <th className="w-[16%] py-2 pr-4 font-medium">As quoted</th>
            <th className="py-2 pr-4 font-medium">
              {normalized
                ? `Landed per ${baseUnit}, vs baseline`
                : "Number on the page, and the saving a naive tool claims"}
            </th>
            <th className="w-[22%] py-2 font-medium">Status</th>
          </tr>
        </thead>
        <tbody className="max-sm:block">
          {comparison.rows.map((row, index) => {
            const status = rowStatus(row, comparison);
            const name = row.supplier.name;
            const current =
              comparison.baseline?.supplier.id === row.supplier.id;
            const fx =
              row.raw.currency !== comparison.currency &&
              row.normalized?.fx_rate != null
                ? `${row.raw.currency} at ${formatNumber(row.normalized.fx_rate)}`
                : null;
            const meta = [
              row.quote_reference,
              current ? "current supplier" : null,
              fx,
            ]
              .filter((part) => part !== null)
              .join(" · ");
            return (
              <tr
                key={`${row.supplier.id}-${row.quote_reference ?? index.toString()}`}
                data-testid={
                  status.key === "best"
                    ? "best-row"
                    : row.status === "blocked"
                      ? `blocked-row-${name}`
                      : undefined
                }
                className="animate-rise border-b border-line/60 max-sm:block max-sm:py-2"
              >
                <td className={`${cell} pr-4`}>
                  <p className="font-medium">{name}</p>
                  {meta === "" ? null : (
                    <p className="mt-0.5 text-[11px] text-dim">{meta}</p>
                  )}
                </td>
                <td
                  className={`${cell} whitespace-nowrap pr-4 font-mono text-[11px]`}
                >
                  {asQuoted(row, comparison.currency)}
                </td>
                <td className={`${cell} pr-4 max-sm:pr-0`}>
                  {normalized ? (
                    <LandedCell
                      row={row}
                      comparison={comparison}
                      baseUnit={baseUnit}
                      scale={scale}
                      first={index === firstBar}
                    />
                  ) : (
                    <RawCell row={row} currency={comparison.currency} />
                  )}
                </td>
                <td className={cell} data-testid={`status-${name}`}>
                  <StatusDot tone={status.tone}>{status.label}</StatusDot>
                  {status.note === null && status.check === null ? null : (
                    <p className="mt-0.5 text-[11.5px] text-mut">
                      {status.note}
                      {status.check === null ? null : (
                        <>
                          {" "}
                          <Link
                            className="text-fg underline hover:text-need"
                            to="/review"
                            search={checkSearch(status.check)}
                          >
                            Answer in Check
                          </Link>
                        </>
                      )}
                    </p>
                  )}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
