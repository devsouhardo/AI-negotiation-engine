import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { createFileRoute, Link } from "@tanstack/react-router";
import { useEffect, useMemo, useState } from "react";
import type { ReactElement } from "react";

import { isApiError, isNotFoundError } from "@/api/client";
import type { components } from "@/api/types";
import { OpportunityDetail } from "@/components/opportunities/OpportunityDetail";
import { OpportunityTable } from "@/components/opportunities/OpportunityTable";
import { buttonClass } from "@/components/ui/button";
import {
  EmptyState,
  ErrorState,
  Skeleton,
  SkeletonRows,
} from "@/components/ui/states";
import { apiClient } from "@/lib/apiClient";
import { negotiationsQuery } from "@/lib/journeyQueries";

type Opportunity = components["schemas"]["OpportunityOut"];
type OpportunityDetailOut = components["schemas"]["OpportunityDetailOut"];
type Confidence = components["schemas"]["OpportunityConfidence"];
type Kind = components["schemas"]["OpportunityKind"];
type Status = components["schemas"]["OpportunityStatus"];

type OpportunitySearch = {
  id?: string;
};

export const Route = createFileRoute("/opportunities/")({
  validateSearch: (search): OpportunitySearch => {
    const next: OpportunitySearch = {};
    if (typeof search.id === "string" && search.id !== "") next.id = search.id;
    return next;
  },
  component: OpportunitiesPage,
});

function errorTitle(error: unknown): string {
  if (isApiError(error)) return error.title;
  if (error instanceof Error && error.message.trim() !== "")
    return error.message;
  return "The opportunities could not be loaded";
}

const SELECT = "rounded-md border border-line bg-bg px-2 py-1 text-xs text-fg";

function DetailSkeleton(): ReactElement {
  return (
    <div role="status" aria-label="Loading opportunity" className="grid gap-2">
      <Skeleton className="h-3.5 w-3/4" />
      <Skeleton className="h-2 w-1/2" />
      <Skeleton className="mt-3 h-2.5 w-2/3" />
      <Skeleton className="mt-4 h-10 w-full" />
      <Skeleton className="h-16 w-full" />
    </div>
  );
}

export function OpportunitiesPage(): ReactElement {
  const { id } = Route.useSearch();
  const navigate = Route.useNavigate();
  const queryClient = useQueryClient();
  const [confidence, setConfidence] = useState<Confidence | "">("");
  const [kind, setKind] = useState<Kind | "">("");
  const [status, setStatus] = useState<Status | "">("open");
  const filters = useMemo(() => {
    const next: {
      confidence?: Confidence;
      kind?: Kind;
      status?: Status;
      limit: number;
      offset: number;
    } = { limit: 200, offset: 0 };
    if (confidence !== "") next.confidence = confidence;
    if (kind !== "") next.kind = kind;
    if (status !== "") next.status = status;
    return next;
  }, [confidence, kind, status]);
  const listQuery = useQuery({
    queryKey: ["opportunities", filters],
    queryFn: async (): Promise<Opportunity[]> => {
      const { data } = await apiClient.GET("/opportunities", {
        params: { query: filters },
      });
      return data?.items ?? [];
    },
  });
  const detailQuery = useQuery({
    queryKey: ["opportunity", id],
    enabled: id !== undefined,
    queryFn: async (): Promise<OpportunityDetailOut> => {
      if (id === undefined) throw new Error("Choose an opportunity");
      const { data } = await apiClient.GET("/opportunities/{opportunity_id}", {
        params: { path: { opportunity_id: id } },
      });
      if (data === undefined)
        throw new Error("The API returned no opportunity");
      return data;
    },
  });
  const negotiations = useQuery({
    ...negotiationsQuery,
    enabled: detailQuery.data !== undefined,
  });
  const negotiationId =
    negotiations.data?.find((negotiation) => negotiation.opportunity_id === id)
      ?.id ?? null;
  const dismissMutation = useMutation({
    mutationFn: async (reason: string): Promise<Opportunity> => {
      if (id === undefined) throw new Error("Choose an opportunity");
      const { data } = await apiClient.POST(
        "/opportunities/{opportunity_id}/dismiss",
        {
          params: { path: { opportunity_id: id } },
          body: { reason },
        },
      );
      if (data === undefined)
        throw new Error("The API returned no dismissed opportunity");
      return data;
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["opportunities"] });
      void queryClient.invalidateQueries({ queryKey: ["opportunity", id] });
    },
  });
  const startMutation = useMutation({
    mutationFn: startNegotiation,
  });

  useEffect(() => {
    document.title = "Opportunities · APRON";
  }, []);

  async function startNegotiation(): Promise<void> {
    if (id === undefined) return;
    const { data } = await apiClient.POST(
      "/opportunities/{opportunity_id}/negotiate",
      { params: { path: { opportunity_id: id } } },
    );
    if (data === undefined) throw new Error("The API returned no negotiation");
    // In-place navigation keeps the cache, so refresh what starting a negotiation changed.
    for (const queryKey of [["opportunities"], ["opportunity"], ["negotiations"], ["home"]]) {
      void queryClient.invalidateQueries({ queryKey });
    }
    await navigate({ to: "/negotiations/$id", params: { id: data.id } });
  }

  function select(idToSelect: string): void {
    void navigate({ to: "/opportunities", search: { id: idToSelect } });
  }

  const opportunities = listQuery.data ?? [];
  const filtered = confidence !== "" || kind !== "" || status !== "open";
  return (
    <section aria-labelledby="opportunities-heading" className="max-w-[1400px]">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 id="opportunities-heading" className="text-lg font-semibold">
            Opportunities
          </h1>
          <p className="mt-0.5 text-xs text-mut">
            Savings APRON found. A number shows only when the evidence holds.
          </p>
        </div>
        <div className="flex flex-wrap gap-3">
          <label className="grid gap-1 text-[11px] text-dim">
            Confidence
            <select
              aria-label="Confidence filter"
              className={SELECT}
              value={confidence}
              onChange={(event) => {
                setConfidence(event.target.value as Confidence | "");
              }}
            >
              <option value="">All confidence</option>
              <option value="verified">Verified</option>
              <option value="probable">Probable</option>
              <option value="unverified">Unverified</option>
            </select>
          </label>
          <label className="grid gap-1 text-[11px] text-dim">
            Kind
            <select
              aria-label="Kind filter"
              className={SELECT}
              value={kind}
              onChange={(event) => {
                setKind(event.target.value as Kind | "");
              }}
            >
              <option value="">All kinds</option>
              <option value="cheaper_quote">Cheaper quote</option>
              <option value="contract_breach">Contract breach</option>
              <option value="anomaly">Price anomaly</option>
              <option value="consolidation">Consolidation</option>
              <option value="terms">Better terms</option>
            </select>
          </label>
          <label className="grid gap-1 text-[11px] text-dim">
            Status
            <select
              aria-label="Status filter"
              className={SELECT}
              value={status}
              onChange={(event) => {
                setStatus(event.target.value as Status | "");
              }}
            >
              <option value="open">Open</option>
              <option value="dismissed">Dismissed</option>
              <option value="negotiating">Negotiating</option>
              <option value="won">Won</option>
              <option value="lost">Lost</option>
              <option value="">All statuses</option>
            </select>
          </label>
        </div>
      </div>
      {listQuery.isError ? (
        // The retry sits beside the alert, not in it: the alert reads as the API's title alone.
        <div className="flex flex-wrap items-end gap-2">
          <ErrorState
            message={errorTitle(listQuery.error)}
            stale={listQuery.data !== undefined}
          />
          <button
            type="button"
            className={buttonClass("secondary", "sm")}
            onClick={() => void listQuery.refetch()}
          >
            Try again
          </button>
        </div>
      ) : null}
      {listQuery.isPending ? (
        <SkeletonRows rows={5} columns={3} label="Loading opportunities" />
      ) : null}
      {listQuery.isSuccess && opportunities.length === 0 ? (
        <EmptyState
          title="No opportunities match these filters."
          reason={
            filtered
              ? "Other filters may show some."
              : "APRON opens one when a verified quote lands below what you pay now."
          }
          actions={
            filtered ? (
              <button
                type="button"
                className={buttonClass("secondary")}
                onClick={() => {
                  setConfidence("");
                  setKind("");
                  setStatus("open");
                }}
              >
                Clear filters
              </button>
            ) : (
              <Link className={buttonClass("secondary")} to="/compare">
                Compare quotes
              </Link>
            )
          }
        />
      ) : null}
      {opportunities.length > 0 || id !== undefined ? (
        <div className="mt-5 grid gap-6 lg:grid-cols-[minmax(0,1.2fr)_minmax(24rem,0.8fr)]">
          {opportunities.length > 0 ? (
            <OpportunityTable
              opportunities={opportunities}
              selectedId={id ?? null}
              onSelect={select}
            />
          ) : null}
          <div className="lg:border-l lg:border-line lg:pl-6">
            {/* isLoading, not isPending: with no row selected the query is disabled, which v5 reports as pending. */}
            {detailQuery.isLoading ? <DetailSkeleton /> : null}
            {detailQuery.isError ? (
              isNotFoundError(detailQuery.error) ? (
                <>
                  <ErrorState message="Not found" />
                  <p className="mt-1 text-xs text-mut">
                    This opportunity does not exist or is not in your workspace.
                  </p>
                </>
              ) : (
                <ErrorState
                  message={errorTitle(detailQuery.error)}
                  onRetry={() => void detailQuery.refetch()}
                />
              )
            ) : null}
            {detailQuery.data ? (
              <OpportunityDetail
                opportunity={detailQuery.data}
                negotiationId={negotiationId}
                dismissPending={dismissMutation.isPending}
                startPending={startMutation.isPending}
                onDismiss={(reason) => {
                  dismissMutation.mutate(reason);
                }}
                onStartNegotiation={() => {
                  startMutation.mutate();
                }}
              />
            ) : id === undefined ? (
              <p className="py-2 text-xs text-idle">
                Select an opportunity to see why APRON trusts the number.
              </p>
            ) : null}
            {dismissMutation.isError ? (
              <ErrorState message={errorTitle(dismissMutation.error)} />
            ) : null}
            {startMutation.isError ? (
              <ErrorState message={errorTitle(startMutation.error)} />
            ) : null}
          </div>
        </div>
      ) : null}
    </section>
  );
}
