import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { useEffect, useRef, useState, type ReactElement } from "react";

import type { components } from "@/api/types";
import { isApiError } from "@/api/client";
import { buttonClass } from "@/components/ui/button";
import { ProgressBar, StatusDot } from "@/components/ui/status";
import { apiClient } from "@/lib/apiClient";
import { downloadFromApi } from "@/lib/download";
import { formatNumber } from "@/lib/format";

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

// app/services/import_tabular.py REASON_*: why a row was rejected, as the end of "Rejected rows ...".
const REJECT_REASONS: Record<string, string> = {
  "missing supplier_name": "had no supplier name",
  "unit_price not numeric": "had no usable unit price",
  "quantity not positive": "had a quantity of zero or less",
  "date unparseable": "had a date APRON could not read",
  "tax_included value not recognized": "had a tax flag APRON could not read",
  "currency not ISO 4217": "had a currency that is not a three letter code",
  "row has overflow cells": "had more cells than the header",
};

/** "Rejected rows had no usable unit price." or, for several reasons, a count per reason. */
export function rejectedSentence(
  byReason: Readonly<Record<string, number>>,
): string {
  const reasons = Object.entries(byReason);
  const text = (reason: string): string =>
    REJECT_REASONS[reason] ?? "had a value APRON could not use";
  const only = reasons.length === 1 ? reasons[0] : undefined;
  if (only !== undefined) return `Rejected rows ${text(only[0])}.`;
  return `Rejected rows: ${reasons.map(([reason, count]) => `${formatNumber(String(count))} ${text(reason)}`).join(", ")}.`;
}

const count = (value: number): string => formatNumber(String(value));

export type ImportProgressProps = {
  run: ImportRun;
};

/**
 * One import run, polled while it runs: rows done of the file's total on a bar with live new,
 * updated, skipped and rejected counts, then how many rows landed with the rejected rows to
 * download and, for prices, a link to them; or a failure with its reason.
 */
export function ImportProgress({ run }: ImportProgressProps): ReactElement {
  const queryClient = useQueryClient();
  const [actionError, setActionError] = useState<string | null>(null);
  const [retrying, setRetrying] = useState(false);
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
  const rows = counts?.rows ?? run.rows_total;
  const inserted = counts?.inserted ?? run.inserted;
  const updated = counts?.updated ?? run.updated;
  const skipped = counts?.skipped ?? run.skipped;
  const rejected = counts?.rejected ?? run.rejected;
  const processed = inserted + updated + skipped + rejected;

  // A finished run changes the imports list (and a failed parse is only on the run row), so
  // refresh it once when this run stops.
  const wasActive = useRef(isActive(status));
  useEffect(() => {
    if (wasActive.current && !isActive(status)) {
      void queryClient.invalidateQueries({ queryKey: ["imports"] });
    }
    wasActive.current = isActive(status);
  }, [queryClient, status]);

  const breakdown = `${count(inserted)} new · ${count(updated)} updated · ${count(skipped)} skipped · ${count(rejected)} rejected`;

  const retry = async (): Promise<void> => {
    if (run.job_id === null) return;
    setActionError(null);
    setRetrying(true);
    try {
      await apiClient.POST("/jobs/{job_id}/retry", {
        params: { path: { job_id: run.job_id } },
      });
      await reportQuery.refetch();
    } catch (error) {
      setActionError(
        isApiError(error) && error.status === 403
          ? "Only an admin can retry an import."
          : "The import could not be retried. Try again.",
      );
    } finally {
      setRetrying(false);
    }
  };

  const download = (): void => {
    setActionError(null);
    downloadFromApi(
      `/imports/${run.id}/rejected.csv`,
      `import-${run.id}-rejected.csv`,
    ).catch(() => {
      setActionError("The rejected rows could not be downloaded. Try again.");
    });
  };

  // The file would not parse (the run failed, #782), or the job dead-lettered after its retries.
  const unreadable = status === "failed" || run.status === "failed";
  const failed = unreadable || status === "dead";
  // A purchase order or invoice import adds prices; an item list adds only items.
  const addedPrices =
    report !== undefined &&
    report.template !== "item_master" &&
    inserted + updated > 0;
  const canDownload = rejected > 0 && report !== undefined;

  return (
    <div
      className="min-w-48 text-[11px]"
      data-status={failed ? "failed" : status}
    >
      {failed ? (
        <>
          <StatusDot tone="bad">Import failed</StatusDot>
          <p className="mt-1 text-mut">
            {unreadable
              ? "APRON could not read this file as a table. Fix the file and upload it again."
              : "The import stopped before it finished, and none of its rows were saved."}
          </p>
          {!unreadable && run.job_id !== null ? (
            <button
              type="button"
              className={`mt-2 ${buttonClass("secondary", "sm")}`}
              disabled={retrying}
              onClick={() => void retry()}
            >
              {retrying ? "Retrying" : "Retry import"}
            </button>
          ) : null}
        </>
      ) : status === "queued" ? (
        <StatusDot tone="idle">Waiting to start</StatusDot>
      ) : isActive(status) ? (
        <>
          <StatusDot tone="work">
            {rows > 0
              ? `Importing · ${count(processed)} of ${count(rows)} rows`
              : "Importing"}
          </StatusDot>
          {rows > 0 ? (
            <>
              <ProgressBar
                value={processed}
                max={rows}
                label="Rows imported"
                className="mt-1.5 w-full"
              />
              <p className="mt-1 text-mut">{breakdown} so far</p>
            </>
          ) : null}
        </>
      ) : (
        <>
          <p>
            <StatusDot tone="ok">
              {/* A re-import of the same rows skips them all: say so, not "imported". */}
              {inserted + updated === 0 && skipped > 0
                ? `Nothing new · ${count(skipped)} rows already imported`
                : `${count(inserted + updated)} rows imported`}
            </StatusDot>
            {rejected > 0 ? (
              <span className="text-mut"> · {count(rejected)} rejected</span>
            ) : null}
          </p>
          <p className="mt-1 text-mut">{breakdown}</p>
          {canDownload ? (
            <p className="mt-1 text-mut">
              {rejectedSentence(report.by_reason)} Fix them in the file and
              upload it again; rows already imported are skipped.
            </p>
          ) : null}
          {canDownload || addedPrices ? (
            <div className="mt-2 flex flex-wrap gap-2">
              {canDownload ? (
                <button
                  type="button"
                  className={buttonClass("secondary", "sm")}
                  onClick={download}
                >
                  Download rejected rows
                </button>
              ) : null}
              {addedPrices ? (
                <Link to="/items" className={buttonClass("ghost", "sm")}>
                  See new price history
                </Link>
              ) : null}
            </div>
          ) : null}
        </>
      )}
      {reportQuery.isError ? (
        <p className="mt-1 text-bad">
          The latest import counts could not be loaded; showing the last known
          ones.
        </p>
      ) : null}
      {actionError !== null ? (
        <p role="alert" className="mt-1 text-bad">
          {actionError}
        </p>
      ) : null}
    </div>
  );
}
