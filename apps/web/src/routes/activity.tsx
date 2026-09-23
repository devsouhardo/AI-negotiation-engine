import { useQuery } from "@tanstack/react-query";
import { createFileRoute, useNavigate } from "@tanstack/react-router";
import { useEffect } from "react";
import type { ReactElement } from "react";

import { isApiError } from "@/api/client";
import { AuditTable, auditFilterFromSearch } from "@/components/activity/AuditTable";
import type { AuditFilter } from "@/components/activity/AuditTable";
import { RunsTable } from "@/components/activity/RunsTable";
import { ToolsMatrix } from "@/components/activity/ToolsMatrix";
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
};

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
    queryKey: ["activity-runs", search.run_kind, search.run_status],
    enabled: tab === "runs",
    queryFn: async () => {
      const { data } = await apiClient.GET("/activity/runs", {
        params: {
          query: {
            ...(search.run_kind === undefined ? {} : { kind: search.run_kind }),
            ...(search.run_status === undefined ? {} : { status: search.run_status }),
          },
        },
      });
      if (data === undefined) throw new Error("The API returned no runs");
      return data;
    },
  });

  const auditQuery = useQuery({
    queryKey: ["activity-audit", search.entity_type, search.entity_id],
    enabled: tab === "audit",
    queryFn: async () => {
      const { data } = await apiClient.GET("/activity/audit", {
        params: {
          query: {
            ...(search.entity_type === undefined ? {} : { entity_type: search.entity_type }),
            ...(search.entity_id === undefined ? {} : { entity_id: search.entity_id }),
          },
        },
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
  const withRunFilter = (key: "run_kind" | "run_status", value: string): ActivitySearch => {
    const kind = key === "run_kind" ? value : (search.run_kind ?? "");
    const status = key === "run_status" ? value : (search.run_status ?? "");
    const next: ActivitySearch = {};
    if (kind !== "") next.run_kind = kind;
    if (status !== "") next.run_status = status;
    return next;
  };
  const setAuditFilter = (filter: AuditFilter): void => {
    setSearch({ tab: "audit", ...filter });
  };

  return (
    <div className="max-w-5xl">
      <h1 className="text-lg font-semibold mb-1">AI activity and audit</h1>
      <p className="text-xs text-mut mb-4">
        Every agent run: which tools, what it produced, whether policy allowed it. Blocked runs
        are the system working, not failing.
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
            <label className="flex items-center gap-1">
              Kind
              <input
                type="text"
                value={search.run_kind ?? ""}
                onChange={(event) => {
                  setSearch(withRunFilter("run_kind", event.target.value));
                }}
                className="border border-line bg-bg px-1 py-0.5"
              />
            </label>
            <label className="flex items-center gap-1">
              Status
              <select
                value={search.run_status ?? ""}
                onChange={(event) => {
                  setSearch(withRunFilter("run_status", event.target.value));
                }}
                className="border border-line bg-bg px-1 py-0.5"
              >
                <option value="">all</option>
                <option value="ok">ok</option>
                <option value="blocked">blocked</option>
                <option value="error">error</option>
              </select>
            </label>
          </div>
          {runsQuery.isPending ? <p className="text-xs text-mut">Loading runs</p> : null}
          {runsQuery.isError ? (
            <p role="alert" className="text-xs text-bad">{errorTitle(runsQuery.error, "The runs could not be loaded")}</p>
          ) : null}
          {runsQuery.data ? <RunsTable runs={runsQuery.data.items} /> : null}
        </div>
      ) : null}

      {tab === "audit" ? (
        <div>
          {auditQuery.isError ? (
            <p role="alert" className="text-xs text-bad">{errorTitle(auditQuery.error, "The audit log could not be loaded")}</p>
          ) : null}
          <AuditTable
            rows={auditQuery.data?.items ?? []}
            filter={auditFilterFromSearch(search)}
            onFilter={setAuditFilter}
          />
          {auditQuery.isPending ? <p className="text-xs text-mut">Loading audit rows</p> : null}
        </div>
      ) : null}

      {tab === "tools" ? (
        <div>
          <h2 className="font-semibold text-sm mb-2">
            Tool permissions (fixed in code, independent of model output)
          </h2>
          {toolsQuery.isPending ? <p className="text-xs text-mut">Loading matrix</p> : null}
          {toolsQuery.isError ? (
            <p role="alert" className="text-xs text-bad">{errorTitle(toolsQuery.error, "The matrix could not be loaded")}</p>
          ) : null}
          {toolsQuery.data ? <ToolsMatrix rules={toolsQuery.data} /> : null}
        </div>
      ) : null}
    </div>
  );
}
