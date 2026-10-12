import { useQuery } from "@tanstack/react-query";
import { createFileRoute, useNavigate } from "@tanstack/react-router";
import { useCallback, useEffect } from "react";
import type { ReactElement } from "react";

import { isApiError } from "@/api/client";
import { AuditTable, auditFilterFromSearch, isEntityId } from "@/components/activity/AuditTable";
import type { AuditFilter } from "@/components/activity/AuditTable";
import { DebouncedInput } from "@/components/activity/DebouncedInput";
import { PAGE_SIZE, Pager } from "@/components/activity/Pager";
import { RunsTable } from "@/components/activity/RunsTable";
import { ToolsMatrix } from "@/components/activity/ToolsMatrix";
import { ErrorState, SkeletonRows } from "@/components/ui/states";
import { apiClient } from "@/lib/apiClient";

type Tab = "runs" | "audit" | "tools";

type ActivitySearch = {
  tab?: Tab;
  entity_type?: string;
  entity_id?: string;
  // Prefixed: every route's search keys share one router-wide type, and
  // documents.index already owns a narrower `kind` and `status`.
  run_kind?: string;
  run_status?: string;
  run_offset?: number;
  audit_offset?: number;
};

function offsetFrom(value: unknown): number | undefined {
  const parsed = typeof value === "number" ? value : typeof value === "string" ? Number(value) : NaN;
  return Number.isInteger(parsed) && parsed > 0 ? parsed : undefined;
}

/** The runs request for the current URL: one page of PAGE_SIZE at the URL's offset. */
export function runsQueryParams(search: ActivitySearch): {
  kind?: string;
  status?: string;
  limit: number;
  offset: number;
} {
  return {
    ...(search.run_kind === undefined ? {} : { kind: search.run_kind }),
    ...(search.run_status === undefined ? {} : { status: search.run_status }),
    limit: PAGE_SIZE,
    offset: search.run_offset ?? 0,
  };
}

/** The audit request for the current URL. An entity id that is not a whole id is
 *  never sent: the API would reject it. */
export function auditQueryParams(search: ActivitySearch): {
  entity_type?: string;
  entity_id?: string;
  limit: number;
  offset: number;
} {
  return {
    ...(search.entity_type === undefined ? {} : { entity_type: search.entity_type }),
    ...(search.entity_id === undefined || !isEntityId(search.entity_id) ? {} : { entity_id: search.entity_id }),
    limit: PAGE_SIZE,
    offset: search.audit_offset ?? 0,
  };
}

const TABS: Array<[Tab, string]> = [
  ["runs", "Runs"],
  ["audit", "Audit"],
  ["tools", "Tools"],
];

export const Route = createFileRoute("/activity")({
  validateSearch: (search): ActivitySearch => {
    const next: ActivitySearch = {};
    if (search.tab === "audit" || search.tab === "tools") next.tab = search.tab;
    const filter = auditFilterFromSearch(search);
    if (filter.entity_type !== undefined) next.entity_type = filter.entity_type;
    if (filter.entity_id !== undefined) next.entity_id = filter.entity_id;
    if (typeof search.run_kind === "string" && search.run_kind !== "") next.run_kind = search.run_kind;
    if (typeof search.run_status === "string" && search.run_status !== "") next.run_status = search.run_status;
    const runOffset = offsetFrom(search.run_offset);
    if (runOffset !== undefined) next.run_offset = runOffset;
    const auditOffset = offsetFrom(search.audit_offset);
    if (auditOffset !== undefined) next.audit_offset = auditOffset;
    return next;
  },
  component: ActivityPage,
});

function errorTitle(error: unknown, fallback: string): string {
  if (isApiError(error)) return error.title;
  if (error instanceof Error && error.message.trim() !== "") return error.message;
  return fallback;
}

export function ActivityPage(): ReactElement {
  const search = Route.useSearch();
  const navigate = useNavigate({ from: "/activity" });
  const tab: Tab = search.tab === "audit" || search.tab === "tools" ? search.tab : "runs";

  const runsQuery = useQuery({
    queryKey: ["activity-runs", runsQueryParams(search)],
    enabled: tab === "runs",
    queryFn: async () => {
      const { data } = await apiClient.GET("/activity/runs", {
        params: { query: runsQueryParams(search) },
      });
      if (data === undefined) throw new Error("The API returned no runs");
      return data;
    },
  });

  const auditQuery = useQuery({
    queryKey: ["activity-audit", auditQueryParams(search)],
    enabled: tab === "audit",
    queryFn: async () => {
      const { data } = await apiClient.GET("/activity/audit", {
        params: { query: auditQueryParams(search) },
      });
      if (data === undefined) throw new Error("The API returned no audit rows");
      return data;
    },
  });

  const toolsQuery = useQuery({
    queryKey: ["activity-tools"],
    enabled: tab === "tools",
    queryFn: async () => {
      const { data } = await apiClient.GET("/activity/tools");
      if (data === undefined) throw new Error("The API returned no tool matrix");
      return data;
    },
  });

  useEffect(() => {
    document.title = "AI activity · APRON";
  }, []);

  const setSearch = (next: ActivitySearch): void => {
    void navigate({ search: next });
  };
  // Filter edits replace the history entry so Back leaves the screen instead of
  // stepping through every value typed; a changed filter starts at the first page.
  const setFilter = useCallback(
    (next: ActivitySearch): void => {
      void navigate({ search: next, replace: true });
    },
    [navigate],
  );
  const withRunFilter = (key: "run_kind" | "run_status", value: string): ActivitySearch => {
    const kind = key === "run_kind" ? value : (search.run_kind ?? "");
    const status = key === "run_status" ? value : (search.run_status ?? "");
    const next: ActivitySearch = {};
    if (kind !== "") next.run_kind = kind;
    if (status !== "") next.run_status = status;
    return next;
  };
  const setAuditFilter = (filter: AuditFilter): void => {
    setFilter({ tab: "audit", ...filter });
  };
  const withOffset = (key: "run_offset" | "audit_offset", offset: number): ActivitySearch => {
    const next: ActivitySearch = {};
    for (const [name, value] of Object.entries(search) as Array<[keyof ActivitySearch, never]>) {
      if (name !== key) next[name] = value;
    }
    if (offset > 0) next[key] = offset;
    return next;
  };
  const runsFiltered = search.run_kind !== undefined || search.run_status !== undefined;

  return (
    <div className="max-w-5xl">
      <h1 className="text-lg font-semibold mb-1">AI activity and audit</h1>
      <p className="text-xs text-mut mb-4">
        Every time the AI ran: the tools it used, what it produced, and whether policy let it act.
        A blocked run is a safety check doing its job, not a fault.
      </p>
      <div role="tablist" className="mb-4 flex gap-2 text-xs">
        {TABS.map(([id, label]) => (
          <button
            key={id}
            type="button"
            role="tab"
            aria-selected={tab === id}
            onClick={() => {
              setSearch(id === "runs" ? {} : { tab: id });
            }}
            className={`border px-2 py-1 ${tab === id ? "border-fg" : "border-line text-mut"}`}
          >
            {label}
          </button>
        ))}
      </div>

      {tab === "runs" ? (
        <div>
          <div className="mb-3 flex flex-wrap gap-3 text-xs">
            <DebouncedInput
              label="Job"
              value={search.run_kind ?? ""}
              onCommit={(value) => {
                setFilter(withRunFilter("run_kind", value.trim()));
              }}
            />
            <label className="flex items-center gap-1">
              Result
              <select
                value={search.run_status ?? ""}
                onChange={(event) => {
                  setFilter(withRunFilter("run_status", event.target.value));
                }}
                className="rounded-md border border-line bg-bg px-1 py-0.5"
              >
                <option value="">All</option>
                <option value="ok">Completed</option>
                <option value="blocked">Blocked</option>
                <option value="error">Failed</option>
              </select>
            </label>
          </div>
          {runsQuery.isError ? (
            <ErrorState
              message={`Couldn't load the runs: ${errorTitle(runsQuery.error, "no answer from the API")}.`}
              stale={runsQuery.data !== undefined}
              onRetry={() => void runsQuery.refetch()}
            />
          ) : null}
          {runsQuery.isLoading ? <SkeletonRows label="Loading runs" columns={6} /> : null}
          {runsQuery.data ? (
            <>
              <RunsTable
                runs={runsQuery.data.items}
                filtered={runsFiltered}
                onClearFilters={() => {
                  setFilter({});
                }}
              />
              <Pager
                label="Runs"
                total={runsQuery.data.total}
                offset={search.run_offset ?? 0}
                onOffset={(offset) => {
                  setSearch(withOffset("run_offset", offset));
                }}
              />
            </>
          ) : null}
        </div>
      ) : null}

      {tab === "audit" ? (
        <div>
          {auditQuery.isError ? (
            <ErrorState
              message={`Couldn't load the audit log: ${errorTitle(auditQuery.error, "no answer from the API")}.`}
              stale={auditQuery.data !== undefined}
              onRetry={() => void auditQuery.refetch()}
            />
          ) : null}
          <AuditTable
            rows={auditQuery.data?.items}
            filter={auditFilterFromSearch(search)}
            onFilter={setAuditFilter}
          />
          {auditQuery.isLoading ? <SkeletonRows label="Loading the audit log" columns={5} /> : null}
          {auditQuery.data ? (
            <Pager
              label="Audit"
              total={auditQuery.data.total}
              offset={search.audit_offset ?? 0}
              onOffset={(offset) => {
                setSearch(withOffset("audit_offset", offset));
              }}
            />
          ) : null}
        </div>
      ) : null}

      {tab === "tools" ? (
        <div>
          <h2 className="font-semibold text-sm mb-2">
            What the AI may do. Fixed in code; nothing the AI writes can change it.
          </h2>
          {toolsQuery.isError ? (
            <ErrorState
              message={`Couldn't load the permissions: ${errorTitle(toolsQuery.error, "no answer from the API")}.`}
              stale={toolsQuery.data !== undefined}
              onRetry={() => void toolsQuery.refetch()}
            />
          ) : null}
          {toolsQuery.isLoading ? <SkeletonRows label="Loading permissions" columns={3} /> : null}
          {toolsQuery.data ? <ToolsMatrix rules={toolsQuery.data} /> : null}
        </div>
      ) : null}
    </div>
  );
}
