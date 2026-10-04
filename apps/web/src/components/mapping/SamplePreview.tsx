import type { ReactElement } from "react";

export type SampleCell = string | string[] | null;
export type SampleRow = Readonly<Record<string, SampleCell>>;

export type SamplePreviewProps = {
  columns: readonly string[];
  sample: readonly SampleRow[];
};

function formatCell(value: SampleCell | undefined): string {
  if (value === null || value === undefined) return "";
  return Array.isArray(value) ? value.join(", ") : value;
}
export function SamplePreview({
  columns,
  sample,
}: SamplePreviewProps): ReactElement {
  return (
    <div
      className="overflow-x-auto border border-line"
      tabIndex={0}
      aria-label="Sample rows"
    >
      {/* Focusable so a keyboard can scroll the table sideways (axe scrollable-region-focusable). */}
      <table className="w-full min-w-max border-collapse text-left text-xs">
        <caption className="sr-only">Detected columns and sample values</caption>
        <thead>
          <tr className="border-b border-line text-[11px] uppercase tracking-wide text-mut">
            {columns.map((column) => (
              <th key={column} scope="col" className="px-2 py-2 font-medium">
                {column}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {sample.length === 0 ? (
            <tr>
              <td
                colSpan={Math.max(columns.length, 1)}
                className="px-2 py-3 text-mut"
              >
                No sample rows returned.
              </td>
            </tr>
          ) : (
            sample.map((row, index) => (
              <tr key={index} className="border-b border-line last:border-b-0">
                {columns.map((column) => (
                  <td key={column} className="max-w-56 px-2 py-2 align-top">
                    {formatCell(row[column]) || <span className="text-dim">blank</span>}
                  </td>
                ))}
              </tr>
            ))
          )}
        </tbody>
      </table>
    </div>
  );
}
