import type { ChangeEvent, ReactElement } from "react";

export type ColumnMap = Readonly<Record<string, string>>;

export type ColumnMapperProps = {
  columns: readonly string[];
  targets: readonly string[];
  /** Targets the template accepts but does not require, shown in their own group. */
  optionalTargets?: readonly string[];
  /** Display labels keyed by target. */
  labels?: Readonly<Record<string, string>>;
  requiredTargets: ReadonlySet<string> | readonly string[];
  columnMap: ColumnMap;
  suggested?: boolean;
  /** Targets the API rejected, e.g. two value targets sharing one column. */
  invalidTargets?: ReadonlySet<string>;
  /** Show the mapping without letting the user change it. */
  readOnly?: boolean;
  onChange: (columnMap: Record<string, string>) => void;
};

export function ColumnMapper({
  columns,
  targets,
  optionalTargets = [],
  labels = {},
  requiredTargets,
  columnMap,
  suggested = false,
  invalidTargets,
  readOnly = false,
  onChange,
}: ColumnMapperProps): ReactElement {
  const handleChange = (
    target: string,
    event: ChangeEvent<HTMLSelectElement>,
  ): void => {
    const source = event.currentTarget.value;
    const next = { ...columnMap };
    if (source === "") {
      onChange(
        Object.fromEntries(
          Object.entries(next).filter(
            ([mappedTarget]) => mappedTarget !== target,
          ),
        ),
      );
    } else {
      next[target] = source;
      onChange(next);
    }
  };

  const renderRow = (target: string): ReactElement => {
              const required =
                "has" in requiredTargets
                  ? requiredTargets.has(target)
                  : requiredTargets.includes(target);
              return (
                <tr
                  key={target}
                  className="border-b border-line last:border-b-0"
                >
                  <th scope="row" className="px-2 py-2 font-medium">
                    <span>{target}</span>
                    {labels[target] !== undefined &&
                    labels[target] !== target ? (
                      <span className="ml-1 font-normal text-mut">
                        {labels[target]}
                      </span>
                    ) : null}
                    {required ? (
                      <span className="ml-1 text-warn">required</span>
                    ) : null}
                  </th>
                  <td className="px-2 py-2">
                    <label className="sr-only" htmlFor={`map-${target}`}>
                      Map {target}
                    </label>
                    <select
                      id={`map-${target}`}
                      aria-label={`Map ${target}`}
                      value={columnMap[target] ?? ""}
                      disabled={readOnly}
                      aria-invalid={
                        invalidTargets?.has(target) === true || undefined
                      }
                      onChange={(event) => {
                        handleChange(target, event);
                      }}
                      className={`w-full min-w-48 border bg-bg px-2 py-1 text-xs text-fg ${
                        invalidTargets?.has(target) === true
                          ? "border-bad"
                          : "border-line"
                      }`}
                    >
                      <option value="">Not mapped</option>
                      {columns.map((column) => (
                        <option key={column} value={column}>
                          {column}
                        </option>
                      ))}
                    </select>
                  </td>
                </tr>
              );
  };

  return (
    <div className="border border-line">
      <div className="flex items-center justify-between border-b border-line px-2 py-2">
        <h2 className="text-xs font-semibold">Map columns</h2>
        {suggested ? (
          <span className="text-[10px] uppercase tracking-wide text-warn">
            suggested
          </span>
        ) : null}
      </div>
      {/* Focusable so a keyboard can scroll the table sideways (axe scrollable-region-focusable). */}
      <div className="overflow-x-auto" tabIndex={0} aria-label="Column mapping">
        <table className="w-full border-collapse text-left text-xs">
          <thead>
            <tr className="border-b border-line text-[10px] uppercase tracking-wide text-mut">
              <th scope="col" className="px-2 py-2 font-medium">
                Target
              </th>
              <th scope="col" className="px-2 py-2 font-medium">
                Maps to
              </th>
            </tr>
          </thead>
          <tbody>
            {targets.map(renderRow)}
            {optionalTargets.length > 0 ? (
              <tr className="border-b border-line">
                <th
                  scope="rowgroup"
                  colSpan={2}
                  className="px-2 pt-3 pb-1 text-[10px] font-medium uppercase tracking-wide text-mut"
                >
                  Optional targets
                </th>
              </tr>
            ) : null}
            {optionalTargets.map(renderRow)}
          </tbody>
        </table>
      </div>
    </div>
  );
}
