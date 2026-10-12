import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { createFileRoute, Link, useNavigate } from "@tanstack/react-router";
import { useEffect, useState } from "react";
import type { ReactElement } from "react";

import type { components } from "@/api/types";
import { EventsTable } from "@/components/savings/EventsTable";
import { PeriodPicker, type SavingsPeriodSelection } from "@/components/savings/PeriodPicker";
import { Stages, StagesSkeleton } from "@/components/savings/Stages";
import { buttonClass } from "@/components/ui/button";
import { EmptyState, ErrorState, SkeletonRows } from "@/components/ui/states";
import { apiClient } from "@/lib/apiClient";
import { downloadFromApi } from "@/lib/download";
import {
  currentQuarter,
  isInverted,
  isMonth,
  monthsOf,
  nothingIn,
  periodCaption,
  periodPresets,
  periodQuery,
  type PeriodPreset,
} from "@/lib/savingsPeriod";
import { failureReason, refreshFailed } from "@/lib/staleNote";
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

function SavingsPage(): ReactElement {
  const search = Route.useSearch();
  const navigate = useNavigate();
  const tenantZone = useTenantTimezone();
  // Until the tenant's timezone loads, the browser's stands in, like every tenant date.
  const timezone = tenantZone ?? Intl.DateTimeFormat().resolvedOptions().timeZone;
  const now = new Date();
  const quarter = currentQuarter(now, timezone);
  return (
    <SavingsView
      period={{ from: search.from ?? quarter.from, to: search.to ?? quarter.to }}
      presets={periodPresets(now, timezone)}
      timezone={tenantZone}
      onPeriodChange={(next) => {
        void navigate({ to: "/savings", search: next, replace: true });
      }}
    />
  );
}

export type SavingsViewProps = {
  period: SavingsPeriodSelection;
  /** Last quarter, this quarter, this year, in the tenant's calendar. */
  presets: readonly PeriodPreset[];
  timezone: string | undefined;
  onPeriodChange: (period: SavingsPeriodSelection) => void;
};

export function SavingsView({ period, presets, timezone, onPeriodChange }: SavingsViewProps): ReactElement {
  const [exportFailed, setExportFailed] = useState(false);
  const query = periodQuery(period);
  const valid = !isInverted(period);
  // A backwards period disables both queries; keepPreviousData holds what is on screen,
  // so only the month fields change.
  const summaryQuery = useQuery({
    queryKey: ["savings-summary", query.from, query.to],
    queryFn: async (): Promise<SavingsSummary> => {
      const { data } = await apiClient.GET("/savings/summary", { params: { query } });
      if (data === undefined) throw new Error("The API returned no savings summary");
      return data;
    },
    enabled: valid,
    placeholderData: keepPreviousData,
    staleTime: 0,
    refetchOnWindowFocus: true,
  });
  const eventsQuery = useQuery({
    queryKey: ["savings-events", query.from, query.to],
    queryFn: async (): Promise<SavingsEvent[]> => {
      const { data } = await apiClient.GET("/savings/events", { params: { query } });
      if (data === undefined) throw new Error("The API returned no savings events");
      return data;
    },
    enabled: valid,
    placeholderData: keepPreviousData,
    staleTime: 0,
    refetchOnWindowFocus: true,
  });

  useEffect(() => {
    document.title = "Savings · APRON";
  }, []);

  const summary = summaryQuery.data;
  const events = eventsQuery.data;
  // Everything under the pickers describes the period its figures came from.
  const shown = summary === undefined ? period : monthsOf(summary.period);
  const failed = [summaryQuery, eventsQuery].find((one) => one.isError);
  const thisQuarter = presets.find((preset) => preset.id === "this-quarter");

  return (
    <div className="grid grid-cols-1 gap-4">
      <div className="flex items-start justify-between gap-4">
        <div className="min-w-0">
          <h1 className="text-lg font-semibold">Savings</h1>
          <p className="mt-0.5 text-xs text-mut">
            What APRON found, asked for, got agreed, and saw on a later invoice. Found is never counted as saved.
          </p>
        </div>
        <div className="flex flex-wrap-reverse items-center justify-end gap-2">
          {exportFailed ? (
            <span role="alert" className="text-xs text-bad">
              Couldn't export the savings list. Try again.
            </span>
          ) : null}
          <button
            type="button"
            onClick={() => {
              setExportFailed(false);
              downloadFromApi(
                `/savings/events.csv?${new URLSearchParams(periodQuery(shown)).toString()}`,
                "savings-events.csv",
              ).catch(() => {
                setExportFailed(true);
              });
            }}
            className={buttonClass("secondary")}
          >
            Export CSV
          </button>
        </div>
      </div>

      <PeriodPicker value={period} presets={presets} onChange={onPeriodChange} />

      {failed === undefined ? null : (
        <ErrorState
          message={
            failed.data === undefined
              ? `Couldn't load savings: ${failureReason(failed.error)}.`
              : refreshFailed("savings", failed.error, failed.dataUpdatedAt, timezone)
          }
          onRetry={() => {
            void summaryQuery.refetch();
            void eventsQuery.refetch();
          }}
        />
      )}

      {summary === undefined ? (
        summaryQuery.isLoading ? (
          <StagesSkeleton />
        ) : null
      ) : (
        <Stages summary={summary} caption={periodCaption(shown)} />
      )}

      {events === undefined ? (
        eventsQuery.isLoading ? (
          <SkeletonRows label="Loading savings events" columns={6} rows={3} />
        ) : null
      ) : events.length > 0 ? (
        <div className="mt-1.5">
          <EventsTable events={events} timezone={timezone} />
        </div>
      ) : (summary?.other_periods ?? 0) > 0 ? (
        <div data-testid="savings-empty">
          <EmptyState
            title={nothingIn(shown)}
            reason={`${String(summary?.other_periods)} ${summary?.other_periods === 1 ? "saving falls" : "savings fall"} in other periods.`}
            actions={
              thisQuarter === undefined ? null : (
                <button
                  type="button"
                  className={buttonClass("secondary", "sm")}
                  onClick={() => {
                    onPeriodChange(thisQuarter.period);
                  }}
                >
                  This quarter
                </button>
              )
            }
          />
        </div>
      ) : (
        <div data-testid="savings-empty">
          <EmptyState
            title="No savings yet."
            reason="A saving starts when APRON verifies an opportunity, then moves to asked, agreed and realized."
            actions={
              <Link to="/opportunities" className={buttonClass("secondary", "sm")}>
                See opportunities
              </Link>
            }
          />
        </div>
      )}
    </div>
  );
}
