import { useQuery } from "@tanstack/react-query";
import { createFileRoute } from "@tanstack/react-router";
import { useEffect } from "react";
import type { ReactElement } from "react";

import { isApiError } from "@/api/client";
import type { components } from "@/api/types";
import { apiClient } from "@/lib/apiClient";

type Negotiation = components["schemas"]["NegotiationOut"];

type NegotiationsSearch = { opportunityId?: string };

export const Route = createFileRoute("/negotiations/")({
  validateSearch: (search: Record<string, unknown>): NegotiationsSearch =>
    typeof search.opportunityId === "string" && search.opportunityId !== ""
      ? { opportunityId: search.opportunityId }
      : {},
  component: NegotiationsRoute,
});

function NegotiationsRoute(): ReactElement {
  const { opportunityId } = Route.useSearch();
  return <NegotiationsPage opportunityId={opportunityId} />;
}

function errorTitle(error: unknown): string {
  if (isApiError(error)) return error.title;
  if (error instanceof Error && error.message.trim() !== "") {
    return error.message;
  }
  return "The negotiations could not be loaded";
}

function stateClass(state: string): string {
  if (state === "WAITING_APPROVAL" || state === "COUNTER") {
    return "border-warn text-warn";
  }
  if (state === "ACCEPT") return "border-ok text-ok";
  if (state === "REJECT") return "border-bad text-bad";
  if (state === "CLOSED") return "border-line text-mut";
  return "border-fg text-fg";
}

function riskClass(risk: string | null): string {
  if (risk === "low") return "border-ok text-ok";
  if (risk === "medium") return "border-warn text-warn";
  if (risk === "high" || risk === "critical") return "border-bad text-bad";
  return "border-line text-dim";
}

export function NegotiationsPage({
  opportunityId,
}: {
  opportunityId?: string | undefined;
} = {}): ReactElement {
  const listQuery = useQuery({
    queryKey: ["negotiations"],
    queryFn: async (): Promise<Negotiation[]> => {
      const { data } = await apiClient.GET("/negotiations");
      return data?.items ?? [];
    },
  });

  useEffect(() => {
    document.title = "Negotiations · APRON";
  }, []);

  const negotiations = (listQuery.data ?? []).filter(
    (negotiation) =>
      opportunityId === undefined ||
      negotiation.opportunity_id === opportunityId,
  );

  return (
    <section aria-labelledby="negotiations-heading" className="max-w-[1500px]">
      <div>
        <h1 id="negotiations-heading" className="text-lg font-semibold">
          Negotiations
        </h1>
        <p className="mt-1 text-xs text-mut">
          Each row is a state-machine record. The LLM proposes transitions;
          the control plane performs them.
        </p>
      </div>

      {listQuery.isPending ? (
        <p className="mt-6 text-xs text-mut">Loading negotiations</p>
      ) : null}
      {listQuery.isError ? (
        <p role="alert" className="mt-6 text-xs text-bad">
          {errorTitle(listQuery.error)}
        </p>
      ) : null}
      {!listQuery.isPending && !listQuery.isError && negotiations.length === 0 ? (
        <p className="mt-6 text-xs text-mut">No negotiations yet.</p>
      ) : null}

      {negotiations.length > 0 ? (
        <div
          className="mt-6 overflow-x-auto"
          tabIndex={0}
          aria-label="Negotiations"
        >
          {/* Focusable so a keyboard can scroll the table sideways (axe scrollable-region-focusable). */}
          <table
            data-testid="negotiations-table"
            className="w-full min-w-[900px] border-collapse text-xs"
          >
            <thead>
              <tr className="border-b border-line text-left text-mut">
                <th className="py-2 pr-4 font-normal">ID</th>
                <th className="py-2 pr-4 font-normal">Supplier</th>
                <th className="py-2 pr-4 font-normal">Item</th>
                <th className="py-2 pr-4 font-normal">State</th>
                <th className="py-2 pr-4 font-normal">Risk</th>
                <th className="py-2 pr-4 font-normal">Round</th>
                <th className="py-2 font-normal">Owner</th>
              </tr>
            </thead>
            <tbody>
              {negotiations.map((negotiation) => (
                <tr
                  key={negotiation.id}
                  data-testid={`negotiation-row-${negotiation.id}`}
                  className="cursor-pointer border-b border-line/60 hover:bg-sur"
                  onClick={() => {
                    window.location.assign(`/negotiations/${negotiation.id}`);
                  }}
                >
                  <td className="whitespace-nowrap py-3 pr-4 font-mono text-[11px] text-mut">
                    <a href={`/negotiations/${negotiation.id}`}>
                      {negotiation.id.slice(0, 8)}
                    </a>
                  </td>
                  <td className="py-3 pr-4">
                    {negotiation.supplier_name ?? "unknown supplier"}
                  </td>
                  <td className="py-3 pr-4">
                    {negotiation.item_name ?? "unknown item"}
                  </td>
                  <td className="whitespace-nowrap py-3 pr-4">
                    <span
                      className={`inline-block border px-1.5 py-0.5 text-[11px] uppercase ${stateClass(negotiation.state)}`}
                    >
                      {negotiation.state}
                    </span>
                  </td>
                  <td className="whitespace-nowrap py-3 pr-4">
                    <span
                      className={`inline-block border px-1.5 py-0.5 text-[11px] uppercase ${riskClass(negotiation.risk_tier)}`}
                    >
                      {negotiation.risk_tier ?? "unscored"}
                    </span>
                  </td>
                  <td className="py-3 pr-4">{negotiation.round}</td>
                  <td className="py-3 text-mut">
                    {negotiation.owner_name ?? "unassigned"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
    </section>
  );
}
