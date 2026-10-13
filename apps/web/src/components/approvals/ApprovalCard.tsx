import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import type { ReactElement } from "react";

import type { components } from "@/api/types";
import { parseFirewall } from "@/components/negotiation/ClaimMarks";
import { DraftEditor } from "@/components/negotiation/DraftEditor";
import { FirewallTable } from "@/components/negotiation/FirewallTable";
import { PolicyChecks, policyChecks } from "@/components/negotiation/PolicyChecks";
import { negotiationQuery } from "@/components/negotiation/queries";
import { riskSentence } from "@/components/negotiation/risk";
import { ReplyQuote } from "@/components/negotiation/SupplierReplyPanel";
import { buttonClass } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/states";
import { subjectLinkOptions } from "@/lib/subjectLink";
import { formatPrice } from "@/lib/format";
import { formatTenantDateTime, formatTenantDay, useTenantTimezone } from "@/lib/tenantTime";

import { DecisionButtons, type ApprovalAction } from "./DecisionButtons";

type Approval = components["schemas"]["ApprovalOut"];

export type ApprovalCardProps = {
  approval: Approval;
  /** The tenant's max concession, for the risk words before the draft has loaded. */
  maxConcessionPct: string | null;
  actions: ReadonlyArray<ApprovalAction>;
  disabledReason?: string;
  busy: boolean;
  onDecision: (action: ApprovalAction, note?: string) => void;
};

/**
 * One pending approval as the decision it is: the email that will go out with every
 * number marked, where each number came from, the policy checks and the risk in words,
 * with Reject and Approve in place. The same pieces the negotiation workspace shows.
 */
export function ApprovalCard({
  approval,
  maxConcessionPct,
  actions,
  disabledReason,
  busy,
  onDecision,
}: ApprovalCardProps): ReactElement {
  const timezone = useTenantTimezone();
  const link = approval.subject_link;
  const negotiationId = link?.route === "/negotiations/$id" ? link.params["id"] : undefined;
  const detail = useQuery({
    ...negotiationQuery(negotiationId ?? ""),
    enabled: negotiationId !== undefined,
  });
  const message = detail.data?.messages.find((candidate) => candidate.id === approval.subject_id) ?? null;
  const claims = parseFirewall(message)?.claims ?? [];
  // Accepting a supplier's counter (#785): its subject is the reply, not a drafted ask.
  const accepting = approval.action === "accept_counter";

  return (
    <article
      data-testid={`approval-row-${approval.id}`}
      aria-labelledby={`approval-${approval.id}`}
      className="animate-rise rounded-xl border border-line p-4"
    >
      <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-1">
        <div className="min-w-0">
          <h2 id={`approval-${approval.id}`} className="text-sm font-semibold">
            <Link className="hover:underline" {...subjectLinkOptions(approval, { to: "/approvals" })}>
              {approval.subject_summary ?? "An ask to a supplier"}
            </Link>
          </h2>
          <p className="mt-0.5 text-xs text-mut">
            {riskSentence({
              tier: approval.risk_tier,
              reasons: approval.why_this_tier,
              maxConcessionPct: detail.data?.policy_summary.max_concession_pct ?? maxConcessionPct,
            })}
          </p>
        </div>
        <p className="text-[11px] text-dim">
          Requested by {approval.requested_by_name} ·{" "}
          <span>{formatTenantDateTime(approval.created_at, timezone)}</span>
        </p>
      </div>

      {negotiationId === undefined ? null : detail.isLoading ? (
        <div role="status" aria-label="Loading the draft" className="mt-3 grid gap-3 lg:grid-cols-[1.25fr_1fr]">
          <Skeleton className="h-40 w-full" />
          <Skeleton className="h-40 w-full" />
        </div>
      ) : message !== null && detail.data !== undefined && accepting ? (
        <div className="mt-3 max-w-2xl">
          <ReplyQuote message={message} heading="Supplier replied · counter">
            <p className="mt-2">
              Approving agrees{" "}
              {detail.data.counter === null ? "the counter" : `${formatPrice(detail.data.counter.price)}/unit`}
              {approval.agreed_from ? ` from ${formatTenantDay(approval.agreed_from, timezone)}` : ""}. Until then
              nothing is agreed.
            </p>
          </ReplyQuote>
        </div>
      ) : message !== null && detail.data !== undefined ? (
        <div className="mt-3 grid gap-3 lg:grid-cols-[1.25fr_1fr]">
          <DraftEditor
            body={message.body}
            claims={claims}
            editable={false}
            supplierId={detail.data.supplier_id}
            subject={detail.data.email_subject}
          />
          <div className="grid content-start gap-2.5">
            <FirewallTable claims={claims} timezone={timezone} />
            <PolicyChecks
              checks={policyChecks({
                summary: detail.data.policy_summary,
                policyResult: approval.policy_result,
                claims,
              })}
            />
          </div>
        </div>
      ) : detail.isError ? (
        <p className="mt-3 text-xs text-bad">
          The draft could not be loaded.{" "}
          <button
            type="button"
            className={buttonClass("ghost", "sm")}
            onClick={() => {
              void detail.refetch();
            }}
          >
            Try again
          </button>
        </p>
      ) : null}

      <div className="mt-4 flex flex-col-reverse gap-3 border-t border-line pt-3 sm:flex-row sm:items-center sm:justify-between">
        <p className="text-center text-xs text-mut sm:text-left">
          {accepting
            ? "Approving records the agreed price. APRON never sends email."
            : "After approval the buyer opens it in their mail app and sends it. APRON never sends email."}
        </p>
        <DecisionButtons
          approval={approval}
          allowedActions={actions}
          {...(disabledReason === undefined ? {} : { disabledReason })}
          busy={busy}
          onDecision={onDecision}
        />
      </div>
    </article>
  );
}
