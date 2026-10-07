import type { ReactElement } from "react";

import type { components } from "@/api/types";
import { formatMoney, formatNumber, formatPercent, formatPrice } from "@/lib/format";

type Comparison = components["schemas"]["Comparison"];
type CompareRow = components["schemas"]["CompareRow"];
type CompareRawQuote = components["schemas"]["CompareRawQuote"];

export type CompareTableProps = {
  comparison: Comparison;
  normalized: boolean;
  baseUnit: string;
};

function rawDescription(raw: CompareRawQuote): string {
  const quantity =
    raw.pack_qty_claimed === null ? "" : ` of ${formatNumber(raw.pack_qty_claimed)}`;
  return `${formatPrice(raw.quoted_price)} / ${raw.quoted_unit}${quantity}`;
}

function taxDescription(raw: CompareRawQuote): string {
  if (raw.tax_included === null) return "not stated";
  const treatment = raw.tax_included ? "inc" : "ex";
  return raw.tax_rate === null ? treatment : `${treatment} ${formatPercent(raw.tax_rate)}`;
}

function freightDescription(raw: CompareRawQuote): string {
  if (raw.freight_amount === null) return "not stated";
  return isZero(raw.freight_amount)
    ? "incl."
    : `${formatMoney(raw.freight_amount)}/order`;
}

function tierDescription(raw: CompareRawQuote): string {
  return raw.min_quantity === null ? "not stated" : `${formatNumber(raw.min_quantity)}+`;
}

function isZero(value: string): boolean {
  return /^-?0(?:\.0+)?$/.test(value);
}

function value(value: string | null): ReactElement {
  return value === null ? (
    <span className="text-dim">not available</span>
  ) : (
    <>{formatPrice(value)}</>
  );
}

function statusLabel(status: CompareRow["status"]): string {
  if (status === "blocked") return "Blocked";
  if (status === "pending") return "Pending";
  return "Comparable";
}

function statusClass(status: CompareRow["status"]): string {
  if (status === "blocked") return "border-bad text-bad";
  if (status === "pending") return "border-warn text-warn";
  return "border-ok text-ok";
}

function normalizedCells(row: CompareRow, best: boolean): ReactElement {
  if (row.status !== "comparable" || row.normalized === null) {
    const text = row.status === "pending" ? "pending" : "not comparable";
    return (
      <td
        colSpan={4}
        data-testid="blocked-numeric-cell"
        className="py-3 text-right text-dim"
      >
        {text}
      </td>
    );
  }

  const landedTestId = best
    ? "best-landed-price"
    : `landed-${row.supplier.name}`;
  return (
    <>
      <td className="py-3 pl-4 text-right tabular-nums">
        {value(row.normalized.unit_price_ex_tax)}
      </td>
      <td className="py-3 pl-4 text-right tabular-nums">
        {value(row.normalized.freight_per_unit)}
      </td>
      <td
        className={`py-3 pl-4 text-right tabular-nums ${best ? "text-ok" : ""}`}
        data-testid={landedTestId}
      >
        {value(row.normalized.landed_unit_price)}
      </td>
      <td
        className="py-3 pl-4 text-right tabular-nums"
        data-testid={`delta-${row.supplier.name}`}
      >
        {row.delta_pct === null ? (
          <span className="text-dim">not available</span>
        ) : (
          `${formatNumber(row.delta_pct)}%`
        )}
      </td>
    </>
  );
}

function rawCells(row: CompareRow): ReactElement {
  if (row.status !== "comparable") {
    return (
      <td
        colSpan={2}
        data-testid="blocked-numeric-cell"
        className="py-3 text-right text-dim"
      >
        {row.status === "pending" ? "pending" : "not comparable"}
      </td>
    );
  }

  return (
    <>
      <td
        className="py-3 pl-4 text-right font-mono tabular-nums"
        data-testid={`naive-number-${row.supplier.name}`}
      >
        {formatPrice(row.naive_number)}
      </td>
      <td
        className={`py-3 pl-4 text-right font-mono tabular-nums ${isZero(row.naive_saving) ? "" : "text-bad"}`}
        data-testid={`naive-saving-${row.supplier.name}`}
      >
        {formatMoney(row.naive_saving)}
      </td>
    </>
  );
}

export function CompareTable({
  comparison,
  normalized,
  baseUnit,
}: CompareTableProps): ReactElement {
  const bestId = comparison.best?.supplier.id;
  return (
    <div className="overflow-x-auto" tabIndex={0} aria-label="Quote comparison">
      {/* Focusable so a keyboard can scroll the table sideways (axe scrollable-region-focusable). */}
      <table
        data-testid="compare-table"
        className="w-full min-w-[980px] border-collapse text-xs"
      >
        <thead>
          <tr className="border-b border-line text-left text-mut">
            <th className="py-2 pr-4 font-normal">Supplier</th>
            <th className="py-2 pr-4 font-normal">As quoted</th>
            <th className="py-2 pr-4 font-normal">Tax</th>
            <th className="py-2 pr-4 font-normal">Incoterm</th>
            <th className="py-2 pr-4 font-normal">Freight</th>
            <th className="py-2 pr-4 font-normal">Tier</th>
            {normalized ? (
              <>
                <th className="py-2 pl-4 text-right font-normal">
                  Ex tax /{baseUnit}
                </th>
                <th className="py-2 pl-4 text-right font-normal">+ freight</th>
                <th className="py-2 pl-4 text-right font-normal">
                  Landed /{baseUnit}
                </th>
                <th className="py-2 pl-4 text-right font-normal">
                  vs baseline
                </th>
              </>
            ) : (
              <>
                <th className="py-2 pl-4 text-right font-normal">
                  Number on page
                </th>
                <th className="py-2 pl-4 text-right font-normal">Savings</th>
              </>
            )}
            <th className="py-2 pl-4 font-normal">Status</th>
          </tr>
        </thead>
        <tbody>
          {comparison.rows.map((row) => {
            const isBest = row.supplier.id === bestId;
            const blockedRow = row.status === "blocked";
            return (
              <tr
                key={`${row.supplier.id}-${row.quote_reference ?? "quote"}`}
                data-testid={
                  blockedRow
                    ? `blocked-row-${row.supplier.name}`
                    : isBest
                      ? "best-row"
                      : undefined
                }
                className="border-b border-line/60 align-top"
              >
                <td className="py-3 pr-4">
                  <p className="font-medium">{row.supplier.name}</p>
                  {row.quote_reference !== null ? (
                    <p className="mt-1 text-[11px] text-mut">
                      {row.quote_reference}
                    </p>
                  ) : null}
                </td>
                <td className="whitespace-nowrap py-3 pr-4 font-mono text-[11px]">
                  {rawDescription(row.raw)}
                </td>
                <td className="whitespace-nowrap py-3 pr-4">
                  {taxDescription(row.raw)}
                </td>
                <td className="whitespace-nowrap py-3 pr-4">
                  {row.raw.incoterm ?? "not stated"}
                </td>
                <td className="whitespace-nowrap py-3 pr-4">
                  {freightDescription(row.raw)}
                </td>
                <td className="whitespace-nowrap py-3 pr-4">
                  {tierDescription(row.raw)}
                </td>
                {normalized ? normalizedCells(row, isBest) : rawCells(row)}
                <td
                  className="whitespace-nowrap py-3 pl-4"
                  data-testid={`status-${row.supplier.name}`}
                >
                  <span
                    className={`inline-block border px-1.5 py-0.5 text-[10px] uppercase tracking-wide ${statusClass(row.status)}`}
                  >
                    {statusLabel(row.status)}
                  </span>
                  {row.blocked_reasons.length > 0 ? (
                    <span className="ml-2 text-[11px] text-bad">
                      {row.blocked_reasons.join(", ")}
                    </span>
                  ) : null}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
