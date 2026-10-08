import { useState } from "react";
import type { ReactElement } from "react";

import type { components } from "@/api/types";

import { ConfidenceBadge } from "./ConfidenceBadge";
import { EvidenceChain } from "./EvidenceChain";

type Opportunity = components["schemas"]["OpportunityDetailOut"];

const NOTES: Record<Opportunity["confidence"], string> = {
  verified: "All comparison inputs sourced. May recommend action.",
  probable: "Assumption present. Human review required before any ask.",
  unverified:
    "Evidence insufficient. Savings not calculated. Routed to review queue.",
};

export function OpportunityDetail({
  opportunity,
  negotiationId = null,
  onDismiss,
  onStartNegotiation,
  dismissPending = false,
  startPending = false,
}: {
  opportunity: Opportunity;
  negotiationId?: string | null;
  onDismiss: (reason: string) => void;
  onStartNegotiation: () => void;
  dismissPending?: boolean;
  startPending?: boolean;
}): ReactElement {
  const [dismissOpen, setDismissOpen] = useState(false);
  const [reason, setReason] = useState("");
  const dismissDisabled = dismissPending || reason.trim() === "";
  const reviewAction =
    opportunity.confidence === "probable"
      ? "Resolve assumption in review"
      : "Open review item";

  return (
    <section
      className="border border-line p-4"
      aria-labelledby="opportunity-detail-heading"
    >
      <h2 id="opportunity-detail-heading" className="text-sm font-semibold">
        {opportunity.id.slice(0, 8)} · {opportunity.title}
      </h2>
      <div className="mt-2 flex flex-wrap gap-2">
        <ConfidenceBadge confidence={opportunity.confidence} />
        <span className="border border-line px-1.5 py-0.5 text-[10px] uppercase tracking-wide">
          {opportunity.kind.replaceAll("_", " ")}
        </span>
        <span className="border border-line px-1.5 py-0.5 text-[10px] uppercase tracking-wide">
          {opportunity.supplier.name}
        </span>
        {opportunity.item === null ? null : (
          <span className="border border-line px-1.5 py-0.5 text-[10px] uppercase tracking-wide">
            {opportunity.item.name}
          </span>
        )}
      </div>
      <p role="note" className="mt-4 border border-line p-3 text-xs text-mut">
        {NOTES[opportunity.confidence]}
      </p>
      <div className="mt-4">
        <EvidenceChain opportunity={opportunity} />
      </div>
      <div className="mt-4 flex flex-wrap gap-2 text-xs">
        {opportunity.confidence === "verified" &&
        opportunity.status === "open" ? (
          <button
            type="button"
            className="border border-ok px-3 py-1 text-ok disabled:cursor-not-allowed disabled:border-line disabled:text-dim"
            disabled={!opportunity.can_negotiate || startPending}
            title={
              opportunity.can_negotiate
                ? undefined
                : (opportunity.negotiate_block_reason ??
                  "Supplier is not eligible for negotiation.")
            }
            onClick={onStartNegotiation}
          >
            Start negotiation
          </button>
        ) : opportunity.confidence === "verified" ? (
          <a
            className="border border-ok px-3 py-1 text-ok hover:border-fg"
            href={
              negotiationId === null
                ? `/negotiations?opportunityId=${opportunity.id}`
                : `/negotiations/${negotiationId}`
            }
          >
            Open negotiation
          </a>
        ) : (
          <a
            className="border border-line px-3 py-1 hover:border-fg"
            href="/review"
          >
            {reviewAction}
          </a>
        )}
        <a
          className="border border-line px-3 py-1 hover:border-fg"
          href={`/compare?itemId=${opportunity.item?.id ?? ""}`}
        >
          Quote comparison
        </a>
        {opportunity.item === null ? null : (
          <a
            className="border border-line px-3 py-1 hover:border-fg"
            href={`/items/${opportunity.item.id}`}
          >
            Price history
          </a>
        )}
        <button
          type="button"
          className="border border-line px-3 py-1 hover:border-fg disabled:cursor-not-allowed disabled:text-dim"
          disabled={opportunity.status === "dismissed" || dismissPending}
          onClick={() => {
            setDismissOpen(true);
          }}
        >
          Dismiss
        </button>
      </div>
      {dismissOpen ? (
        <div className="mt-3 flex max-w-xl flex-wrap items-end gap-2 border-t border-line pt-3 text-xs">
          <label className="grid min-w-64 flex-1 gap-1 text-mut">
            Dismiss reason
            <input
              aria-label="Dismiss reason"
              className="border border-line bg-bg px-2 py-1 text-fg"
              value={reason}
              onChange={(event) => {
                setReason(event.target.value);
              }}
            />
          </label>
          <button
            type="button"
            className="border border-bad px-3 py-1 text-bad disabled:cursor-not-allowed disabled:border-line disabled:text-dim"
            disabled={dismissDisabled}
            onClick={() => {
              onDismiss(reason.trim());
            }}
          >
            Confirm dismiss
          </button>
        </div>
      ) : null}
    </section>
  );
}
