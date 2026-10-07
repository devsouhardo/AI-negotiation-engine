import { useQuery } from "@tanstack/react-query";
import { createFileRoute, useNavigate } from "@tanstack/react-router";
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
import {
  currentQuarter,
  isInverted,
  isMonth,
  periodCaption,
  periodQuery,
} from "@/lib/savingsPeriod";
import { useTenantTimezone } from "@/lib/tenantTime";

type SavingsSummary = components["schemas"]["SavingsSummary"];
type SavingsEvent = components["schemas"]["SavingsEventRead"];

type SavingsSearch = { from?: string | undefined; to?: string | undefined };

// A blank month is kept (an open bound); anything else that is not YYYY-MM is dropped.
function monthParam(value: unknown): string | undefined {
  return value === "" || isMonth(value) ? value : undefined;
}

export const Route = createFileRoute("/savings")({
  // Both keys are always returned: the router lays this over the raw search, so an
  // omitted key would let a malformed value through.
  validateSearch: (search): SavingsSearch => ({
    from: monthParam(search.from),
    to: monthParam(search.to),
  }),
  component: SavingsPage,
});

function errorTitle(error: unknown, fallback: string): string {
  if (isApiError(error)) return error.title;
  if (error instanceof Error && error.message.trim() !== "") {
    return error.message;
  }
  return fallback;
}

function SavingsPage(): ReactElement {
  const search = Route.useSearch();
  const navigate = useNavigate();
  // Until the tenant's timezone loads, the browser's stands in, like every tenant date.
  const timezone =
    useTenantTimezone() ?? Intl.DateTimeFormat().resolvedOptions().timeZone;
  const quarter = currentQuarter(new Date(), timezone);
  const period = {
    from: search.from ?? quarter.from,
    to: search.to ?? quarter.to,
  };
  return (
    <SavingsView
      period={period}
      onPeriodChange={(next) => {
        void navigate({ to: "/savings", search: next, replace: true });
      }}
    />
  );
}

export type SavingsViewProps = {
  period: SavingsPeriodSelection;
  onPeriodChange: (period: SavingsPeriodSelection) => void;
};

export function SavingsView({
  period,
  onPeriodChange,
}: SavingsViewProps): ReactElement {
  const [exportFailed, setExportFailed] = useState(false);
  const query = periodQuery(period);
  const valid = !isInverted(period);
  const summaryQuery = useQuery({
    queryKey: ["savings-summary", query.from, query.to],
    queryFn: async (): Promise<SavingsSummary> => {
      const { data } = await apiClient.GET("/savings/summary", {
        params: { query },
      });
      if (data === undefined)
        throw new Error("The API returned no savings summary");
      return data;
    },
    enabled: valid,
    staleTime: 0,
    refetchOnWindowFocus: true,
  });
  const eventsQuery = useQuery({
    queryKey: ["savings-events", query.from, query.to],
    queryFn: async (): Promise<SavingsEvent[]> => {
      const { data } = await apiClient.GET("/savings/events", {
        params: { query },
      });
      if (data === undefined)
        throw new Error("The API returned no savings events");
      return data;
    },
    enabled: valid,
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
                `/savings/events.csv?${new URLSearchParams(query).toString()}`,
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

      <PeriodPicker value={period} onChange={onPeriodChange} />

      {valid && summaryQuery.isPending ? (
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
      {valid && summary ? (
        <>
          <StageBars summary={summary} />
          <p className="-mt-5 text-xs text-mut">
            {summary.currency} /yr equivalent · {periodCaption(period)} ·
            realized requires a later invoice or PO at the agreed price
          </p>
        </>
      ) : null}

      {valid && eventsQuery.isPending ? (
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
      {valid && !eventsQuery.isPending && !eventsQuery.isError ? (
        <EventsTable events={eventsQuery.data} />
      ) : null}
    </div>
  );
}
