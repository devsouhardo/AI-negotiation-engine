import { useQuery } from "@tanstack/react-query";
import { createFileRoute } from "@tanstack/react-router";
import { useEffect, useState } from "react";
import type { ReactElement } from "react";

import { isApiError } from "@/api/client";
import type { components } from "@/api/types";
import { EventsTable } from "@/components/savings/EventsTable";
import {
  PeriodPicker,
  type SavingsPeriodSelection,
} from "@/components/savings/PeriodPicker";
import { StageBars } from "@/components/savings/StageBars";
import { apiClient } from "@/lib/apiClient";
import { downloadFromApi } from "@/lib/download";

type SavingsSummary = components["schemas"]["SavingsSummary"];
type SavingsEvent = components["schemas"]["SavingsEventRead"];

const DEFAULT_PERIOD: SavingsPeriodSelection = {
  from: "2026-07",
  to: "2026-09",
};

const DAYS_IN_MONTH: Readonly<Record<string, string>> = {
  "01": "31",
  "02": "28",
  "03": "31",
  "04": "30",
  "05": "31",
  "06": "30",
  "07": "31",
  "08": "31",
  "09": "30",
  "10": "31",
  "11": "30",
  "12": "31",
};

export const Route = createFileRoute("/savings")({
  component: SavingsPage,
});

function errorTitle(error: unknown, fallback: string): string {
  if (isApiError(error)) return error.title;
  if (error instanceof Error && error.message.trim() !== "") {
    return error.message;
  }
  return fallback;
}

function monthBoundary(month: string, end: boolean): string | undefined {
  if (!/^\d{4}-\d{2}$/u.test(month)) return undefined;
  const day = end ? DAYS_IN_MONTH[month.slice(-2)] : "01";
  return day === undefined ? undefined : `${month}-${day}`;
}

function periodQuery(period: SavingsPeriodSelection): {
  from?: string;
  to?: string;
} {
  const from = monthBoundary(period.from, false);
  const to = monthBoundary(period.to, true);
  return {
    ...(from === undefined ? {} : { from }),
    ...(to === undefined ? {} : { to }),
  };
}

export function SavingsPage(): ReactElement {
  const [period, setPeriod] = useState<SavingsPeriodSelection>(DEFAULT_PERIOD);
  const [exportFailed, setExportFailed] = useState(false);
  const summaryQuery = useQuery({
    queryKey: ["savings-summary", period.from, period.to],
    queryFn: async (): Promise<SavingsSummary> => {
      const { data } = await apiClient.GET("/savings/summary", {
        params: { query: periodQuery(period) },
      });
      if (data === undefined)
        throw new Error("The API returned no savings summary");
      return data;
    },
    staleTime: 0,
    refetchOnWindowFocus: true,
  });
  const eventsQuery = useQuery({
    queryKey: ["savings-events"],
    queryFn: async (): Promise<SavingsEvent[]> => {
      const { data } = await apiClient.GET("/savings/events");
      if (data === undefined)
        throw new Error("The API returned no savings events");
      return data;
    },
    staleTime: 0,
    refetchOnWindowFocus: true,
  });

  useEffect(() => {
    document.title = "Savings · APRON";
  }, []);

  const summary = summaryQuery.data;

  return (
    // grid-cols-1 lets the column shrink below the events table, which scrolls instead of the page.
    <div className="grid grid-cols-1 gap-8">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-lg font-medium">Savings</h1>
          <p className="mt-1 text-xs text-mut">
            Four stages, never collapsed. Identified is never reported as
            realized.
          </p>
        </div>
        <div className="grid justify-items-end gap-1">
          <button
            type="button"
            onClick={() => {
              setExportFailed(false);
              downloadFromApi(
                "/savings/events.csv",
                "savings-events.csv",
              ).catch(() => {
                setExportFailed(true);
              });
            }}
            className="border border-line px-3 py-2 text-xs text-fg hover:bg-line focus:bg-line"
          >
            Export CSV
          </button>
          {exportFailed ? (
            <p className="text-xs text-bad">Unable to export savings events</p>
          ) : null}
        </div>
      </div>

      <PeriodPicker value={period} onChange={setPeriod} />

      {summaryQuery.isPending ? (
        <p className="text-xs text-mut">Loading savings summary</p>
      ) : null}
      {summaryQuery.isError ? (
        <p role="alert" className="text-xs text-bad">
          {errorTitle(
            summaryQuery.error,
            "The savings summary could not be loaded",
          )}
        </p>
      ) : null}
      {summary ? (
        <>
          <StageBars summary={summary} />
          <p className="-mt-5 text-xs text-mut">
            {summary.currency} /yr equivalent · Q3 2026 · realized requires a
            later invoice or PO at the agreed price
          </p>
        </>
      ) : null}

      {eventsQuery.isPending ? (
        <p className="text-xs text-mut">Loading savings events</p>
      ) : null}
      {eventsQuery.isError ? (
        <p role="alert" className="text-xs text-bad">
          {errorTitle(
            eventsQuery.error,
            "The savings events could not be loaded",
          )}
        </p>
      ) : null}
      {!eventsQuery.isPending && !eventsQuery.isError ? (
        <EventsTable events={eventsQuery.data} />
      ) : null}
    </div>
  );
}
