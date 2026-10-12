import type { ReactElement } from "react";

import type { components } from "@/api/types";
import { buttonClass } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/states";
import { StatusDot, type Tone } from "@/components/ui/status";
import { formatMoney } from "@/lib/format";
import { formatTenantDateTime, useTenantTimezone } from "@/lib/tenantTime";

type Run = components["schemas"]["RunOut"];

export type RunsTableProps = {
  runs: Run[];
  /** Whether a kind or status filter is applied, which changes what "empty" means. */
  filtered?: boolean;
  onClearFilters?: () => void;
};

// A blocked run is held for safety, a failed one broke: both red, each with its reason.
const RESULT: Record<string, { tone: Tone; label: string }> = {
  ok: { tone: "ok", label: "completed" },
  blocked: { tone: "bad", label: "blocked" },
  error: { tone: "bad", label: "failed" },
};

function toolsCalled(run: Run): string {
  if (run.actions.length === 0) return "none";
  return run.actions
    .map((action) => (action.allowed ? action.tool : `${action.tool} (denied)`))
    .join(", ");
}

/** Agent runs newest first. A blocked run is the system working, not failing: it
 *  is highlighted and carries its reason in the Why cell. */
export function RunsTable({ runs, filtered = false, onClearFilters }: RunsTableProps): ReactElement {
  const timezone = useTenantTimezone();
  if (runs.length === 0)
    return filtered ? (
      <EmptyState
        title="No runs match these filters."
        reason="Other runs are hidden by the kind or result chosen above."
        actions={
          onClearFilters === undefined ? null : (
            <button type="button" className={buttonClass("secondary", "sm")} onClick={onClearFilters}>
              Clear filters
            </button>
          )
        }
      />
    ) : (
      <EmptyState
        title="No agent runs yet."
        reason="A run is logged each time the AI reads a document, looks for a saving or drafts an ask."
      />
    );
  return (
    // Focusable so a keyboard can scroll the table sideways (axe scrollable-region-focusable).
    <div className="overflow-x-auto" tabIndex={0} aria-label="Agent runs">
      <table className="w-full text-xs">
        <thead>
          <tr className="text-left text-mut">
            <th className="py-1 pr-3 font-normal">Time</th>
            <th className="py-1 pr-3 font-normal">Job</th>
            <th className="py-1 pr-3 font-normal">Tools called</th>
            <th className="py-1 pr-3 font-normal">Why</th>
            <th className="py-1 pr-3 font-normal">Cost · tokens in / out · ms</th>
            <th className="py-1 font-normal">Result</th>
          </tr>
        </thead>
        <tbody>
          {runs.map((run) => {
            const blocked = run.status === "blocked";
            const result = RESULT[run.status] ?? { tone: "idle", label: run.status };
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
                <td className="py-1.5 pr-3">{run.kind.replaceAll("_", " ")}</td>
                <td className="py-1.5 pr-3 font-mono text-dim">
                  {toolsCalled(run)}
                </td>
                <td className="py-1.5 pr-3 text-mut">{run.reason ?? ""}</td>
                <td className="py-1.5 pr-3 whitespace-nowrap text-mut">
                  {run.cost_usd === null ? "n/a" : formatMoney(run.cost_usd)} · {run.input_tokens} /{" "}
                  {run.output_tokens} · {run.duration_ms}
                </td>
                <td className="py-1.5 whitespace-nowrap">
                  <StatusDot tone={result.tone}>{result.label}</StatusDot>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
