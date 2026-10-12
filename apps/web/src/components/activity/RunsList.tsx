import { Link } from "@tanstack/react-router";
import type { ReactElement } from "react";

import type { components } from "@/api/types";
import { buttonClass } from "@/components/ui/button";
import { FilterTabs } from "@/components/ui/FilterTabs";
import { EmptyState, ErrorState, Skeleton } from "@/components/ui/states";
import { StatusDot } from "@/components/ui/status";

import { JOB_OPTIONS, jobLabel, runResult, runTime, type RunStatus } from "./words";

type RunPage = components["schemas"]["RunPage"];
type Run = components["schemas"]["RunOut"];

const EMPTY_STATUS: Record<RunStatus, string> = {
  ok: "No run completed.",
  blocked: "No run was blocked.",
  error: "No run failed.",
};

export type RunsListProps = {
  /** The loaded page, kept on screen while a refresh fails. */
  page: RunPage | undefined;
  loading: boolean;
  /** The red line above the list, already worded; null when the last load worked. */
  error: string | null;
  onRetry: () => void;
  status: RunStatus | undefined;
  kind: string | undefined;
  selected: string | undefined;
  /** Every run the tenant has, for "N runs are hidden by this filter". */
  totalRuns: number | undefined;
  timezone: string | undefined;
  now: number;
  onStatus: (status: RunStatus | undefined) => void;
  onKind: (kind: string | undefined) => void;
  onSelect: (id: string) => void;
  onClearFilters: () => void;
};

/**
 * AI runs newest first, each as its job in plain words, what it worked on, its result
 * and time. Result tabs carry counts; "Any job" narrows to one job.
 */
export function RunsList({
  page,
  loading,
  error,
  onRetry,
  status,
  kind,
  selected,
  totalRuns,
  timezone,
  now,
  onStatus,
  onKind,
  onSelect,
  onClearFilters,
}: RunsListProps): ReactElement {
  const counts = page?.counts;
  const filtered = status !== undefined || kind !== undefined;
  return (
    <section aria-label="Runs list" className="min-w-0">
      <div className="flex flex-wrap items-center gap-1 border-b border-line px-3 py-2.5">
        <FilterTabs<RunStatus>
          tabs={[
            { id: undefined, label: "All", count: counts?.all },
            { id: "ok", label: "Completed", count: counts?.ok },
            { id: "blocked", label: "Blocked", count: counts?.blocked, tone: "bad" },
            { id: "error", label: "Failed", count: counts?.error, tone: "bad" },
          ]}
          active={status}
          onChange={onStatus}
        />
        <label className="ml-auto text-[11.5px] text-mut">
          <span className="sr-only">Job</span>
          <select
            value={kind ?? ""}
            onChange={(event) => {
              onKind(event.target.value === "" ? undefined : event.target.value);
            }}
            // Sized to the chosen job, not the longest one, so it sits beside the tabs.
            className="max-w-[10rem] rounded-md bg-bg px-1.5 py-0.5 text-mut field-sizing-content hover:text-fg"
          >
            <option value="">Any job</option>
            {JOB_OPTIONS.map(([code, words]) => (
              <option key={code} value={code}>
                {words}
              </option>
            ))}
            {kind !== undefined && !JOB_OPTIONS.some(([code]) => code === kind) ? (
              <option value={kind}>{jobLabel(kind)}</option>
            ) : null}
          </select>
        </label>
      </div>

      {error === null ? null : (
        <div className="px-4">
          <ErrorState message={error} onRetry={onRetry} />
        </div>
      )}

      {loading ? (
        <div role="status" aria-label="Loading runs">
          {["w-1/2", "w-3/5", "w-3/4", "w-7/12", "w-2/3"].map((width) => (
            <div key={width} className="grid grid-cols-[1fr_auto] gap-3 border-b border-[#161616] px-4 py-3">
              <div className="grid gap-1.5">
                <Skeleton className={`h-2.5 ${width}`} />
                <Skeleton className="h-2 w-1/3" />
              </div>
              <Skeleton className="h-2.5 w-10" />
            </div>
          ))}
        </div>
      ) : page === undefined ? null : page.items.length === 0 ? (
        <div className="px-4 pb-6">
          {filtered ? (
            <EmptyState
              title={status !== undefined && kind === undefined ? EMPTY_STATUS[status] : "No runs match these filters."}
              reason={
                totalRuns === undefined
                  ? undefined
                  : `${totalRuns.toLocaleString("en-US")} run${totalRuns === 1 ? " is" : "s are"} hidden by this filter.`
              }
              actions={
                <button type="button" className={buttonClass("secondary", "sm")} onClick={onClearFilters}>
                  Clear filters
                </button>
              }
            />
          ) : (
            <EmptyState
              title="No AI runs yet."
              reason="A run is logged each time the AI reads a document, looks for a saving or drafts an ask."
              actions={
                <Link to="/documents" className={buttonClass("primary", "sm")}>
                  Add documents
                </Link>
              }
            />
          )}
        </div>
      ) : (
        <ul aria-label="Runs">
          {page.items.map((run) => (
            <RunRow
              key={run.id}
              run={run}
              selected={run.id === selected}
              time={runTime(run.created_at, now, timezone)}
              onSelect={() => {
                onSelect(run.id);
              }}
            />
          ))}
        </ul>
      )}
    </section>
  );
}

function RunRow({
  run,
  selected,
  time,
  onSelect,
}: {
  run: Run;
  selected: boolean;
  time: string;
  onSelect: () => void;
}): ReactElement {
  const result = runResult(run.status);
  return (
    <li
      data-testid={`run-row-${run.id}`}
      data-status={run.status}
      data-kind={run.kind}
      className={`border-b border-[#161616] transition-colors duration-150 ${selected ? "bg-[#111] shadow-[inset_2px_0_0_var(--color-fg)]" : "hover:bg-sur"}`}
    >
      <button
        type="button"
        aria-current={selected ? "true" : undefined}
        className="grid w-full grid-cols-[minmax(0,1fr)_auto] gap-x-2.5 px-4 py-2.5 text-left text-xs"
        onClick={onSelect}
      >
        <span className="min-w-0">
          <span className="block font-medium text-fg">{jobLabel(run.kind)}</span>
          <span className="block truncate text-[11px] text-dim">{run.subject_name ?? "No record"}</span>
        </span>
        <span className="text-right">
          <StatusDot tone={result.tone}>{result.label}</StatusDot>
          <span className="block text-[11px] text-dim">{time}</span>
        </span>
      </button>
    </li>
  );
}
