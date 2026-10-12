import type { ReactElement } from "react";

import {
  firstSample,
  joinWords,
  type FieldRow,
  type SampleRow,
} from "./fields";

/** The picker value for "the file has no currency column, use the default". No header is a NUL. */
export const USE_DEFAULT = "\u0000default";

export type ColumnMapperProps = {
  rows: readonly FieldRow[];
  columns: readonly string[];
  columnMap: Readonly<Record<string, string>>;
  sample: readonly SampleRow[];
  /** Likely columns per missing field, named in its sample cell. */
  candidates: ReadonlyMap<string, readonly string[]>;
  /** Offered as "Not in file, use USD" on the currency field; the chosen one wins. */
  currencyDefault: string | null;
  baseCurrency: string | undefined;
  /** Fields the API rejected, e.g. two value fields sharing one column. */
  invalidTargets: ReadonlySet<string>;
  /** Show the mapping without letting the user change it. */
  readOnly: boolean;
  /** `value` is a column, "" for none, or USE_DEFAULT. */
  onPick: (target: string, value: string) => void;
};

/**
 * One row per APRON field: its column picker and a sample value from the file. A required
 * field still unfilled is amber, names its likely columns, and sits first (see orderFields).
 */
export function ColumnMapper({
  rows,
  columns,
  columnMap,
  sample,
  candidates,
  currencyDefault,
  baseCurrency,
  invalidTargets,
  readOnly,
  onPick,
}: ColumnMapperProps): ReactElement {
  const defaultCurrency = currencyDefault ?? baseCurrency;

  const sampleCell = (row: FieldRow): ReactElement | null => {
    const column = columnMap[row.key];
    if (column !== undefined) {
      const value = firstSample(sample, column);
      return value === "" ? (
        <span className="text-dim">blank in the first rows</span>
      ) : (
        <>{value}</>
      );
    }
    if (row.state !== "missing") return null;
    const likely = candidates.get(row.key) ?? [];
    return (
      <span className="text-need">
        {likely.length > 0
          ? `${joinWords(likely, "or")}?`
          : "No column looks like this"}
      </span>
    );
  };

  return (
    // Focusable so a keyboard can scroll the table sideways (axe scrollable-region-focusable).
    <div
      className="overflow-x-auto"
      tabIndex={0}
      role="region"
      aria-label="Fields to map"
    >
      <table className="w-full border-collapse text-left text-xs">
        <caption className="sr-only">
          APRON fields and the columns that fill them
        </caption>
        <thead>
          <tr className="border-b border-line text-[11px] text-dim">
            <th scope="col" className="py-2 pr-3 font-medium">
              APRON field
            </th>
            <th scope="col" className="py-2 pr-3 font-medium">
              Your column
            </th>
            <th scope="col" className="hidden py-2 font-medium sm:table-cell">
              Sample
            </th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => {
            const usesDefault =
              row.key === "currency" &&
              columnMap.currency === undefined &&
              currencyDefault !== null;
            const invalid = invalidTargets.has(row.key);
            const tone = invalid
              ? "border-bad text-fg"
              : row.state === "missing"
                ? "border-need text-need"
                : usesDefault
                  ? "border-dashed border-line text-mut"
                  : "border-line text-fg";
            const cell = sampleCell(row);
            return (
              <tr
                key={row.key}
                data-state={row.state}
                className="border-b border-line/60"
              >
                <th scope="row" className="py-2 pr-3 align-top font-normal">
                  <span className={row.required ? "text-fg" : "text-mut"}>
                    {row.label}
                  </span>
                  {row.required ? null : (
                    <span className="ml-1 text-dim">optional</span>
                  )}
                </th>
                <td className="py-2 pr-3 align-top">
                  <select
                    aria-label={`Map ${row.label}`}
                    aria-invalid={invalid || undefined}
                    disabled={readOnly}
                    value={
                      columnMap[row.key] ?? (usesDefault ? USE_DEFAULT : "")
                    }
                    onChange={(event) => {
                      onPick(row.key, event.currentTarget.value);
                    }}
                    className={`w-full max-w-56 rounded-md border bg-bg px-2 py-1 text-xs disabled:opacity-60 ${tone}`}
                  >
                    <option value="">
                      {row.state === "missing"
                        ? "Pick a column"
                        : row.key === "site"
                          ? "Not in file, use default site"
                          : "Not mapped"}
                    </option>
                    {row.key === "currency" && defaultCurrency !== undefined ? (
                      <option value={USE_DEFAULT}>
                        Not in file, use {defaultCurrency}
                      </option>
                    ) : null}
                    {columns.map((column) => (
                      <option key={column} value={column}>
                        {column}
                      </option>
                    ))}
                  </select>
                  {cell === null ? null : (
                    <p className="mt-1 break-words font-mono text-[11px] text-mut sm:hidden">
                      {cell}
                    </p>
                  )}
                </td>
                <td className="hidden max-w-48 break-words py-2 align-top font-mono text-[11px] text-mut sm:table-cell">
                  {cell}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
