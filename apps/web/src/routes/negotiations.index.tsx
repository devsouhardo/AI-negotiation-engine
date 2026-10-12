import { useQuery } from "@tanstack/react-query";
import { createFileRoute, Link, useNavigate } from "@tanstack/react-router";
import { useEffect } from "react";
import type { ReactElement } from "react";

import { isApiError } from "@/api/client";
import type { components } from "@/api/types";
import { buttonClass } from "@/components/ui/button";
import { EmptyState, ErrorState, SkeletonRows } from "@/components/ui/states";
import { StatusDot, StepTrack } from "@/components/ui/status";
import { negotiationsQuery, pendingApprovalsQuery } from "@/lib/journeyQueries";
import {
  HUMAN_STEPS,
  isNegotiationState,
  negotiationSteps,
  whereItStands,
  type NegotiationStepsInput,
} from "@/lib/negotiationActions";

type Negotiation = components["schemas"]["NegotiationOut"];
type Approval = components["schemas"]["ApprovalOut"];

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

/**
 * The step facts a list row has. The list carries no approvals, so a negotiation in
 * WAITING_APPROVAL counts as approved once the pending list loads without it.
 */
function stepsInput(
  negotiation: Negotiation,
  pending: ReadonlySet<string>,
  approvalsLoaded: boolean,
): NegotiationStepsInput & { draftError: string | null } {
  return {
    state: isNegotiationState(negotiation.state) ? negotiation.state : "INITIATED",
    approvalStatus:
      negotiation.state === "WAITING_APPROVAL" && approvalsLoaded && !pending.has(negotiation.id)
        ? "approved"
        : "pending",
    drafting: negotiation.drafting,
    draftHeld: Boolean(negotiation.draft_error),
    draftError: negotiation.draft_error ?? null,
    closedOutcome: negotiation.closed_outcome,
  };
}

function pendingNegotiationIds(approvals: readonly Approval[]): Set<string> {
  return new Set(
    approvals.flatMap((approval) => {
      const link = approval.subject_link;
      const id = link?.route === "/negotiations/$id" ? link.params["id"] : undefined;
      return id === undefined ? [] : [id];
    }),
  );
}

export function NegotiationsPage({
  opportunityId,
}: {
  opportunityId?: string | undefined;
} = {}): ReactElement {
  const navigate = useNavigate();
  const listQuery = useQuery(negotiationsQuery);
  const approvalsQuery = useQuery(pendingApprovalsQuery);

  useEffect(() => {
    document.title = "Negotiations · APRON";
  }, []);

  const pending = pendingNegotiationIds(approvalsQuery.data ?? []);
  const rows = (listQuery.data ?? [])
    .filter((negotiation) => opportunityId === undefined || negotiation.opportunity_id === opportunityId)
    .map((negotiation) => {
      const input = stepsInput(negotiation, pending, approvalsQuery.isSuccess);
      return { negotiation, steps: negotiationSteps(input), standing: whereItStands(input) };
    });
  const open = rows.filter((row) => row.negotiation.state !== "CLOSED").length;
  const needYou = rows.filter((row) => row.standing.tone === "need").length;

  return (
    <section aria-labelledby="negotiations-heading" className="max-w-[1500px]">
      <h1 id="negotiations-heading" className="text-lg font-semibold">
        Negotiations
      </h1>
      {rows.length > 0 ? (
        <p className="mt-1 text-xs text-mut">
          {open} open{needYou > 0 ? <span className="text-need"> · {needYou} need you</span> : null}
        </p>
      ) : null}

      {listQuery.isPending ? <SkeletonRows label="Loading negotiations" rows={4} columns={5} /> : null}
      {listQuery.isError ? (
        <ErrorState
          message={errorTitle(listQuery.error)}
          stale={listQuery.data !== undefined}
          onRetry={() => {
            void listQuery.refetch();
          }}
        />
      ) : null}
      {listQuery.isSuccess && rows.length === 0 ? (
        opportunityId === undefined ? (
          <EmptyState
            title="No negotiations yet."
            reason="A negotiation starts from a saving APRON found: open one in Find and choose Start negotiation."
            actions={
              <Link className={buttonClass("primary", "sm")} to="/opportunities">
                Find a saving to negotiate
              </Link>
            }
          />
        ) : (
          <EmptyState
            title="No negotiation for this saving yet."
            reason="Start one from the saving itself."
            actions={
              <Link className={buttonClass("primary", "sm")} to="/opportunities" search={{ id: opportunityId }}>
                Open the saving
              </Link>
            }
          />
        )
      ) : null}

      {rows.length > 0 ? (
        // Focusable so a keyboard can scroll the table sideways (axe scrollable-region-focusable).
        <div className="mt-5 overflow-x-auto" tabIndex={0} aria-label="Negotiations">
          <table data-testid="negotiations-table" className="w-full min-w-[760px] border-collapse text-xs">
            <thead>
              <tr className="border-b border-line text-left text-dim">
                <th className="py-2 pr-4 font-normal">Supplier and item</th>
                <th className="py-2 pr-4 font-normal">Where it stands</th>
                <th className="py-2 pr-4 font-normal">Risk</th>
                <th className="py-2 pr-4 font-normal">Round</th>
                <th className="py-2 font-normal">Owner</th>
              </tr>
            </thead>
            <tbody>
              {rows.map(({ negotiation, steps, standing }) => {
                const at = steps.findIndex((step) => step !== "done" && step !== "skipped");
                const step = at === -1 ? HUMAN_STEPS.length : at + 1;
                return (
                  <tr
                    key={negotiation.id}
                    data-testid={`negotiation-row-${negotiation.id}`}
                    className="animate-rise cursor-pointer border-b border-line/60 align-top hover:bg-sur"
                    onClick={() => {
                      void navigate({ to: "/negotiations/$id", params: { id: negotiation.id } });
                    }}
                  >
                    <td className="py-3 pr-4">
                      <Link
                        className="font-medium hover:underline"
                        to="/negotiations/$id"
                        params={{ id: negotiation.id }}
                      >
                        {negotiation.supplier_name ?? "Unknown supplier"}
                      </Link>
                      <span className="text-mut"> · {negotiation.item_name ?? "unknown item"}</span>
                    </td>
                    <td className="py-3 pr-4">
                      <StepTrack
                        steps={steps}
                        label={`Step ${String(step)} of ${String(HUMAN_STEPS.length)}`}
                        className="w-44"
                      />
                      <StatusDot tone={standing.tone} className="mt-1.5">
                        {standing.text}
                      </StatusDot>
                    </td>
                    <td className="py-3 pr-4 text-mut">
                      {negotiation.risk_tier === null ? "not scored yet" : `${negotiation.risk_tier} risk`}
                    </td>
                    <td className="py-3 pr-4">{negotiation.round}</td>
                    <td className="py-3 text-mut">{negotiation.owner_name ?? "unassigned"}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      ) : null}
    </section>
  );
}
