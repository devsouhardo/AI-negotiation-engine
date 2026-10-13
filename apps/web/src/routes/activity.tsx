import { keepPreviousData, useQuery, useQueryClient } from "@tanstack/react-query";
import { createFileRoute, useNavigate } from "@tanstack/react-router";
import { useEffect } from "react";
import type { ReactElement } from "react";

import type { components } from "@/api/types";
import { AuditTable, auditFilterFromSearch, isEntityId } from "@/components/activity/AuditTable";
import { PAGE_SIZE, Pager } from "@/components/activity/Pager";
import { RunDetail } from "@/components/activity/RunDetail";
import { RunsList } from "@/components/activity/RunsList";
import { ToolsMatrix } from "@/components/activity/ToolsMatrix";
import type { RunStatus } from "@/components/activity/words";
import { ListDetail } from "@/components/ui/ListDetail";
import { ErrorState, Skeleton, SkeletonRows } from "@/components/ui/states";
import { apiClient } from "@/lib/apiClient";
import { failureReason, refreshFailed } from "@/lib/staleNote";
import { useTenantTimezone } from "@/lib/tenantTime";

type Tab = "runs" | "audit" | "tools";
type RunPage = components["schemas"]["RunPage"];

/** The /activity URL state. Keys are prefixed because every route's search keys share
 *  one router-wide type: documents already owns `kind`, `status` and `selected`. */
export type ActivitySearch = {
  tab?: Tab | undefined;
  /** The run open beside the list. */
  run?: string | undefined;
  run_kind?: string | undefined;
  run_status?: RunStatus | undefined;
  run_offset?: number | undefined;
  entity_type?: string | undefined;
  entity_id?: string | undefined;
  entity_name?: string | undefined;
  audit_offset?: number | undefined;
};

const RUN_STATUSES: readonly RunStatus[] = ["ok", "blocked", "error"];

const text = (value: unknown): string | undefined => (typeof value === "string" && value !== "" ? value : undefined);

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
  entity_name?: string;
  limit: number;
  offset: number;
} {
  return {
    ...(search.entity_type === undefined ? {} : { entity_type: search.entity_type }),
    ...(search.entity_id === undefined || !isEntityId(search.entity_id) ? {} : { entity_id: search.entity_id }),
    ...(search.entity_name === undefined ? {} : { entity_name: search.entity_name }),
    limit: PAGE_SIZE,
    offset: search.audit_offset ?? 0,
  };
}

export const Route = createFileRoute("/activity")({
  // Unknown values read as unset; the router drops unset keys from the URL.
  validateSearch: (search): ActivitySearch => ({
    tab: search.tab === "audit" || search.tab === "tools" ? search.tab : undefined,
    run: text(search.run),
    run_kind: text(search.run_kind),
    run_status: RUN_STATUSES.find((status) => status === search.run_status),
    run_offset: offsetFrom(search.run_offset),
    ...auditFilterFromSearch(search),
    audit_offset: offsetFrom(search.audit_offset),
  }),
  component: ActivityPage,
});

/** AI activity: runs as a list with the selected run beside it, the audit log, and what the AI may do. */
export function ActivityPage(): ReactElement {
  const search = Route.useSearch();
  const navigate = useNavigate({ from: "/activity" });
  const queryClient = useQueryClient();
  const timezone = useTenantTimezone();
  const tab: Tab = search.tab ?? "runs";

  useEffect(() => {
    document.title = "AI activity · APRON";
  }, []);

  const counts = useQuery({
    queryKey: ["activity-counts"],
    queryFn: async () => {
      const { data } = await apiClient.GET("/activity/counts");
      if (data === undefined) throw new Error("The API returned no counts");
      return data;
    },
  });

  const runs = useQuery({
    queryKey: ["activity-runs", runsQueryParams(search)],
    enabled: tab === "runs",
    // A filter change keeps the old rows and tab counts until the new page lands.
    placeholderData: keepPreviousData,
    queryFn: async (): Promise<RunPage> => {
      const { data } = await apiClient.GET("/activity/runs", { params: { query: runsQueryParams(search) } });
      if (data === undefined) throw new Error("The API returned no runs");
      return data;
    },
  });

  const run = useQuery({
    queryKey: ["activity-run", search.run],
    enabled: tab === "runs" && search.run !== undefined,
    queryFn: async () => {
      if (search.run === undefined) throw new Error("No run selected");
      const { data } = await apiClient.GET("/activity/runs/{run_id}", { params: { path: { run_id: search.run } } });
      if (data === undefined) throw new Error("The API returned no run");
      return data;
    },
    // A run picked from the list opens at once from the list's own row, then refreshes.
    initialData: () =>
      queryClient
        .getQueriesData<RunPage>({ queryKey: ["activity-runs"] })
        .flatMap(([, page]) => page?.items ?? [])
        .find((item) => item.id === search.run),
  });

  const tools = useQuery({
    queryKey: ["activity-tools"],
    enabled: tab === "tools" || search.run !== undefined,
    // The permission list is fixed in code.
    staleTime: Infinity,
    queryFn: async () => {
      const { data } = await apiClient.GET("/activity/tools");
      if (data === undefined) throw new Error("The API returned no permission list");
      return data;
    },
  });

  const audit = useQuery({
    queryKey: ["activity-audit", auditQueryParams(search)],
    enabled: tab === "audit",
    placeholderData: keepPreviousData,
    queryFn: async () => {
      const { data } = await apiClient.GET("/activity/audit", { params: { query: auditQueryParams(search) } });
      if (data === undefined) throw new Error("The API returned no audit rows");
      return data;
    },
  });

  // Filters replace the history entry so Back leaves the screen instead of stepping
  // through every value; a changed filter starts at the first page.
  function update(patch: Partial<ActivitySearch>, replace = false): void {
    void navigate({ search: (current) => ({ ...current, ...patch }), replace });
  }

  /** The red line for a failed load: "refresh failed, showing what loaded at" when rows are kept. */
  function failure(what: string, query: { error: unknown; data: unknown; isPlaceholderData: boolean; dataUpdatedAt: number }): string {
    return query.data !== undefined && !query.isPlaceholderData
      ? refreshFailed(what, query.error, query.dataUpdatedAt, timezone)
      : `Couldn't load ${what}: ${failureReason(query.error)}.`;
  }

  const tabs: Array<[Tab, string, number | undefined]> = [
    ["runs", "Runs", counts.data?.runs],
    ["audit", "Audit log", counts.data?.audit],
    ["tools", "What the AI may do", undefined],
  ];

  return (
    <section aria-labelledby="activity-heading" className="max-w-6xl">
      <h1 id="activity-heading" className="text-lg font-semibold">
        AI activity
      </h1>
      <p className="mt-0.5 text-xs text-mut">
        Every time the AI ran: what it used, what it produced, and whether policy let it act. A blocked run is a
        safety check doing its job.
      </p>

      <div role="tablist" aria-label="AI activity" className="mt-4 flex items-end gap-0.5 border-b border-line text-xs">
        {tabs.map(([id, label, count]) => (
          <button
            key={id}
            type="button"
            role="tab"
            aria-selected={tab === id}
            onClick={() => {
              void navigate({ search: id === "runs" ? {} : { tab: id } });
            }}
            className={`-mb-px flex items-center gap-1.5 border-b-2 px-3 py-[7px] transition-colors duration-150 ${tab === id ? "border-fg text-fg" : "border-transparent text-mut hover:text-fg"}`}
          >
            {label}
            {/* Spoken as "Runs 6"; flex drops the space visually. */}
            {count === undefined ? null : " "}
            {count === undefined ? null : (
              <span className="font-mono text-[10.5px] text-dim">{count.toLocaleString("en-US")}</span>
            )}
          </button>
        ))}
      </div>

      {tab === "runs" ? (
        <ListDetail
          list={
            <>
              <RunsList
                page={runs.data}
                loading={runs.isLoading}
                error={runs.isError ? failure("runs", runs) : null}
                onRetry={() => void runs.refetch()}
                status={search.run_status}
                kind={search.run_kind}
                selected={search.run}
                totalRuns={counts.data?.runs}
                timezone={timezone}
                now={runs.dataUpdatedAt}
                onStatus={(status) => {
                  update({ run_status: status, run_offset: undefined }, true);
                }}
                onKind={(kind) => {
                  update({ run_kind: kind, run_offset: undefined }, true);
                }}
                onSelect={(id) => {
                  update({ run: id });
                }}
                onClearFilters={() => {
                  update({ run_kind: undefined, run_status: undefined, run_offset: undefined }, true);
                }}
              />
              {runs.data === undefined ? null : (
                <div className="px-4 pb-3">
                  <Pager
                    label="Runs"
                    total={runs.data.total}
                    offset={search.run_offset ?? 0}
                    onOffset={(offset) => {
                      update({ run_offset: offset > 0 ? offset : undefined });
                    }}
                  />
                </div>
              )}
            </>
          }
          detail={
            search.run === undefined ? null : run.data !== undefined ? (
              <RunDetail key={run.data.id} run={run.data} rules={tools.data} timezone={timezone} />
            ) : run.isError ? (
              <div className="px-5 pb-5">
                <ErrorState message={failure("this run", run)} onRetry={() => void run.refetch()} />
              </div>
            ) : (
              <div role="status" aria-label="Loading the run" className="grid gap-2.5 px-5 py-4">
                <Skeleton className="h-2 w-24" />
                <Skeleton className="h-3.5 w-48" />
                <Skeleton className="h-2.5 w-64 max-w-full" />
                <Skeleton className="mt-3 h-24 w-full" />
              </div>
            )
          }
          placeholder="Pick a run to see each step, what it cost and what policy let it do."
          backLabel="Runs"
          listWidth="420px"
          onBack={() => {
            update({ run: undefined });
          }}
        />
      ) : null}

      {tab === "audit" ? (
        <div>
          {audit.isError ? <ErrorState message={failure("the audit log", audit)} onRetry={() => void audit.refetch()} /> : null}
          <AuditTable
            rows={audit.data?.items}
            filter={auditFilterFromSearch(search)}
            onFilter={(filter) => {
              update(
                {
                  entity_type: filter.entity_type,
                  entity_id: filter.entity_id,
                  entity_name: filter.entity_name,
                  audit_offset: undefined,
                },
                true,
              );
            }}
          />
          {audit.isLoading ? <SkeletonRows label="Loading the audit log" columns={4} /> : null}
          {audit.data ? (
            <Pager
              label="Audit"
              total={audit.data.total}
              offset={search.audit_offset ?? 0}
              onOffset={(offset) => {
                update({ audit_offset: offset > 0 ? offset : undefined });
              }}
            />
          ) : null}
        </div>
      ) : null}

      {tab === "tools" ? (
        <div>
          {tools.isError ? (
            <ErrorState message={failure("the permission list", tools)} onRetry={() => void tools.refetch()} />
          ) : null}
          {tools.isLoading ? <SkeletonRows label="Loading the permission list" columns={3} /> : null}
          {tools.data ? <ToolsMatrix rules={tools.data} /> : null}
        </div>
      ) : null}
    </section>
  );
}
