import type { ReactElement } from "react";

import type { components } from "@/api/types";
import { formatMoney } from "@/lib/format";
import { formatTenantDateTime, useTenantTimezone } from "@/lib/tenantTime";

type Run = components["schemas"]["RunOut"];

export type RunsTableProps = {
  runs: Run[];
  /** Whether a kind or status filter is applied, which changes what "empty" means. */
  filtered?: boolean;
};

function toolsCalled(run: Run): string {
  if (run.actions.length === 0) return "none";
  return run.actions
    .map((action) => (action.allowed ? action.tool : `${action.tool} (denied)`))
    .join(", ");
}

/** Agent runs newest first. A blocked run is the system working, not failing: it
 *  is highlighted and carries its reason in the outcome cell. */
export function RunsTable({ runs, filtered = false }: RunsTableProps): ReactElement {
  const timezone = useTenantTimezone();
  if (runs.length === 0)
    return (
      <p className="text-xs text-mut">
        {filtered ? "No runs match these filters." : "No agent runs yet."}
      </p>
    );
  return (
    // Focusable so a keyboard can scroll the table sideways (axe scrollable-region-focusable).
    <div className="overflow-x-auto" tabIndex={0} aria-label="Agent runs">
      <table className="w-full text-xs">
        <thead>
          <tr className="text-left text-mut">
            <th className="py-1 pr-3 font-normal">Time</th>
            <th className="py-1 pr-3 font-normal">Kind</th>
            <th className="py-1 pr-3 font-normal">Tools called</th>
            <th className="py-1 pr-3 font-normal">Outcome</th>
            <th className="py-1 pr-3 font-normal">Cost / tokens / ms</th>
            <th className="py-1 font-normal">Result</th>
          </tr>
        </thead>
        <tbody>
          {runs.map((run) => {
            const blocked = run.status === "blocked";
            return (
              <tr
                key={run.id}
                data-testid={`run-row-${run.id}`}
                data-status={run.status}
                className={`border-t border-line/60 align-top ${blocked ? "bg-sur" : ""}`}
              >
                <td className="py-1.5 pr-3 whitespace-nowrap text-mut">
                  {formatTenantDateTime(run.created_at, timezone)}
                </td>
                <td className="py-1.5 pr-3">{run.kind}</td>
                <td className="py-1.5 pr-3 font-mono text-dim">
                  {toolsCalled(run)}
                </td>
                <td className="py-1.5 pr-3 text-mut">
                  {run.reason ??
                    (run.status === "ok" ? "completed" : run.status)}
                </td>
                <td className="py-1.5 pr-3 whitespace-nowrap text-mut">
                  {run.cost_usd === null ? "n/a" : formatMoney(run.cost_usd)} · {run.input_tokens} /{" "}
                  {run.output_tokens} · {run.duration_ms}
                </td>
                <td className="py-1.5">
                  <span
                    className={`border px-1.5 ${blocked ? "border-bad text-bad" : run.status === "ok" ? "border-ok text-ok" : "border-warn text-warn"}`}
                  >
                    {run.status}
                  </span>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
