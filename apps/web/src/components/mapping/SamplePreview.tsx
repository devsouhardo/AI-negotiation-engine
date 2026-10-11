import type { ReactElement } from "react";

import { cellText, type SampleRow } from "./fields";

export type SamplePreviewProps = {
  columns: readonly string[];
  sample: readonly SampleRow[];
  /** Field labels filled by each column; a column absent here is unmapped and shown dim. */
  fieldsByColumn: ReadonlyMap<string, readonly string[]>;
  /** Columns named as likely candidates for a field still to map. */
  pickColumns: ReadonlySet<string>;
};

/** The file's first rows, each column headed by the APRON field it fills. */
export function SamplePreview({
  columns,
  sample,
  fieldsByColumn,
  pickColumns,
}: SamplePreviewProps): ReactElement {
  return (
    <section
      aria-labelledby="sample-heading"
      className="rounded-md border border-line p-3"
    >
      <div className="mb-2 flex items-baseline justify-between gap-3 text-[11px] text-dim">
        <h2 id="sample-heading" className="font-normal">
          Your file, first rows
        </h2>
        <span>green = mapped</span>
      </div>
      {/* Focusable so a keyboard can scroll the table sideways (axe scrollable-region-focusable). */}
      <div
        className="overflow-x-auto"
        tabIndex={0}
        role="region"
        aria-label="First rows of the file"
      >
        <table className="w-full min-w-max border-collapse text-left font-mono text-[11px]">
          <thead>
            <tr className="border-b border-line">
              {columns.map((column) => {
                const fields = fieldsByColumn.get(column);
                return (
                  <th
                    key={column}
                    scope="col"
                    className="py-1.5 pr-3 align-bottom font-medium"
                  >
                    <span
                      className={fields === undefined ? "text-dim" : "text-mut"}
                    >
                      {column}
                    </span>
                    {fields !== undefined ? (
                      <span className="block font-sans text-[10px] font-normal text-ok">
                        {fields.join(", ")}
                      </span>
                    ) : pickColumns.has(column) ? (
                      <span className="block font-sans text-[10px] font-normal text-need">
                        pick one
                      </span>
                    ) : null}
                  </th>
                );
              })}
            </tr>
          </thead>
          <tbody>
            {sample.length === 0 ? (
              <tr>
                <td
                  colSpan={Math.max(columns.length, 1)}
                  className="py-2 font-sans text-mut"
                >
                  The file has a header row and no rows under it.
                </td>
              </tr>
            ) : (
              sample.map((row, index) => (
                // Sample rows are positional and never reorder.
                <tr
                  key={index}
                  className="border-b border-line/60 last:border-b-0"
                >
                  {columns.map((column) => (
                    <td
                      key={column}
                      className={`max-w-56 truncate py-1.5 pr-3 ${fieldsByColumn.has(column) ? "text-fg" : "text-dim"}`}
                    >
                      {cellText(row[column])}
                    </td>
                  ))}
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </section>
  );
}
