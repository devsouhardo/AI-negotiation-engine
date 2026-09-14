import { useQuery } from "@tanstack/react-query";
import type { ReactElement } from "react";

import type { components } from "@/api/types";
import { apiClient } from "@/lib/apiClient";

type ImportRun = components["schemas"]["ImportRunRead"];
type ImportReport = components["schemas"]["ImportReport"];

const ACTIVE_IMPORT_STATUSES = new Set(["queued", "running"]);

function isActive(status: string | undefined): boolean {
  return status !== undefined && ACTIVE_IMPORT_STATUSES.has(status);
}

export function importRefetchInterval(
  status: string | undefined,
): number | false {
  return isActive(status) ? 3000 : false;
}

function statusLabel(status: string): string {
  if (status === "queued") return "Import queued";
  if (status === "running") return "Import running";
  if (status === "done") return "Import complete";
  if (status === "failed" || status === "dead") return "Import failed";
  return `Import ${status}`;
}

export type ImportProgressProps = {
  run: ImportRun;
};

export function ImportProgress({ run }: ImportProgressProps): ReactElement {
  const reportQuery = useQuery({
    queryKey: ["import-report", run.id],
    queryFn: async (): Promise<ImportReport> => {
      const response = await apiClient.GET("/imports/{import_run_id}", {
        params: { path: { import_run_id: run.id } },
      });
      if (response.data === undefined) {
        throw new Error("No import report returned");
      }
      return response.data;
    },
    refetchInterval: (query) =>
      importRefetchInterval(query.state.data?.status ?? run.status),
  });

  const report = reportQuery.data;
  const status = report?.status ?? run.status;
  const counts = report?.counts;
  const rejected = counts?.rejected ?? 0;
  const rows = counts?.rows ?? run.rows_total;
  const inserted = counts?.inserted ?? run.inserted;
  const updated = counts?.updated ?? run.updated;
  const skipped = counts?.skipped ?? run.skipped;

  return (
    <div className="min-w-48 text-[11px]">
      <p className={isActive(status) ? "text-warn" : "text-mut"}>
        {statusLabel(status)}
      </p>
      <p className="mt-1 text-mut">
        {rows} rows, {inserted} inserted, {updated} updated, {skipped} skipped,{" "}
        {rejected} rejected
      </p>
      {reportQuery.isError ? (
        <p className="mt-1 text-bad">Unable to load import report</p>
      ) : null}
      {rejected > 0 && report !== undefined ? (
        <a
          className="mt-1 inline-block underline"
          href={`/imports/${run.id}/rejected.csv`}
        >
          Download rejected rows
        </a>
      ) : null}
    </div>
  );
}
