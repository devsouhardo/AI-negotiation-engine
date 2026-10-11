import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { createFileRoute } from "@tanstack/react-router";
import { useEffect, useMemo, useState } from "react";
import type { ReactElement } from "react";

import { isApiError, isNotFoundError } from "@/api/client";
import type { components } from "@/api/types";
import { OpportunityDetail } from "@/components/opportunities/OpportunityDetail";
import { OpportunityTable } from "@/components/opportunities/OpportunityTable";
import { apiClient } from "@/lib/apiClient";

type Opportunity = components["schemas"]["OpportunityOut"];
type OpportunityDetailOut = components["schemas"]["OpportunityDetailOut"];
type Negotiation = components["schemas"]["NegotiationOut"];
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

export function OpportunitiesPage(): ReactElement {
  const { id } = Route.useSearch();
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
  const negotiationsQuery = useQuery({
    queryKey: ["negotiations"],
    enabled: detailQuery.data !== undefined,
    queryFn: async (): Promise<Negotiation[]> => {
      const { data } = await apiClient.GET("/negotiations");
      return data?.items ?? [];
    },
  });
  const negotiationId =
    negotiationsQuery.data?.find(
      (negotiation) => negotiation.opportunity_id === id,
    )?.id ?? null;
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
    window.location.assign(`/negotiations/${data.id}`);
  }

  function select(idToSelect: string): void {
    window.location.assign(
      `/opportunities?id=${encodeURIComponent(idToSelect)}`,
    );
  }

  const opportunities = listQuery.data ?? [];
  return (
    <section aria-labelledby="opportunities-heading" className="max-w-[1600px]">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 id="opportunities-heading" className="text-lg font-semibold">
            Opportunities
          </h1>
          <p className="mt-1 text-xs text-mut">
            Only Verified and Probable rows show a number. Unverified rows never
            display savings.
          </p>
        </div>
        <div className="flex flex-wrap gap-3 text-xs">
          <label className="grid gap-1 text-[11px] text-mut">
            Confidence
            <select
              aria-label="Confidence filter"
              className="border border-line bg-bg px-2 py-1 text-fg"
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
          <label className="grid gap-1 text-[11px] text-mut">
            Kind
            <select
              aria-label="Kind filter"
              className="border border-line bg-bg px-2 py-1 text-fg"
              value={kind}
              onChange={(event) => {
                setKind(event.target.value as Kind | "");
              }}
            >
              <option value="">All kinds</option>
              <option value="cheaper_quote">Cheaper quote</option>
              <option value="contract_breach">Contract breach</option>
              <option value="anomaly">Anomaly</option>
              <option value="consolidation">Consolidation</option>
              <option value="terms">Terms</option>
            </select>
          </label>
          <label className="grid gap-1 text-[11px] text-mut">
            Status
            <select
              aria-label="Status filter"
              className="border border-line bg-bg px-2 py-1 text-fg"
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
      {listQuery.isPending ? (
        <p className="mt-6 text-xs text-mut">Loading opportunities</p>
      ) : null}
      {listQuery.isError ? (
        <p role="alert" className="mt-6 text-xs text-bad">
          {errorTitle(listQuery.error)}
        </p>
      ) : null}
      {!listQuery.isPending &&
      !listQuery.isError &&
      opportunities.length === 0 ? (
        <p className="mt-6 text-xs text-mut">
          No opportunities match these filters.
        </p>
      ) : null}
      {opportunities.length > 0 || id !== undefined ? (
        <div className="mt-6 grid gap-4 lg:grid-cols-[minmax(0,1.2fr)_minmax(26rem,0.8fr)]">
          {opportunities.length > 0 ? (
            <OpportunityTable
              opportunities={opportunities}
              selectedId={id ?? null}
              onSelect={select}
            />
          ) : null}
          <div>
            {/* isLoading, not isPending: with no row selected the query is disabled, which v5 reports as pending. */}
            {detailQuery.isLoading ? (
              <p className="text-xs text-mut">Loading opportunity detail</p>
            ) : null}
            {detailQuery.isError ? (
              <p role="alert" className="text-xs text-bad">
                {isNotFoundError(detailQuery.error)
                  ? "Not found"
                  : errorTitle(detailQuery.error)}
              </p>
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
              <p className="border border-line p-4 text-xs text-mut">
                Select an opportunity to see its evidence chain.
              </p>
            ) : null}
            {dismissMutation.isError ? (
              <p role="alert" className="mt-2 text-xs text-bad">
                {errorTitle(dismissMutation.error)}
              </p>
            ) : null}
            {startMutation.isError ? (
              <p role="alert" className="mt-2 text-xs text-bad">
                {errorTitle(startMutation.error)}
              </p>
            ) : null}
          </div>
        </div>
      ) : null}
    </section>
  );
}
