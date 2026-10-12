import { Link } from "@tanstack/react-router";
import { useState } from "react";
import type { ReactElement } from "react";

import type { components } from "@/api/types";
import { buttonClass } from "@/components/ui/button";

import { ConfidenceBadge } from "./ConfidenceBadge";
import { EvidenceChain } from "./EvidenceChain";
import { KIND_WORDS } from "./OpportunityTable";

type Opportunity = components["schemas"]["OpportunityDetailOut"];

const NOTES: Record<Opportunity["confidence"], string> = {
  verified:
    "Every input traces to a document below, so APRON may recommend acting on it.",
  probable:
    "One input is an assumption. A person checks it before anyone asks the supplier.",
  unverified:
    "The evidence is incomplete, so APRON shows no saving. It waits in Check.",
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
  const verified = opportunity.confidence === "verified";
  const blockReason =
    verified && opportunity.status === "open" && !opportunity.can_negotiate
      ? (opportunity.negotiate_block_reason ??
        "Supplier is not eligible for negotiation.")
      : null;

  return (
    <section
      className="animate-fade"
      aria-labelledby="opportunity-detail-heading"
    >
      <h2 id="opportunity-detail-heading" className="text-sm font-semibold">
        {opportunity.title}
      </h2>
      <p className="mt-0.5 text-[11px] text-dim">
        {[
          KIND_WORDS[opportunity.kind],
          opportunity.supplier.name,
          opportunity.item?.name ?? null,
        ]
          .filter((part) => part !== null)
          .join(" · ")}
      </p>
      <div className="mt-3 text-xs">
        {/* Amber only beside the Check button below; verified needs nobody. */}
        <ConfidenceBadge
          confidence={opportunity.confidence}
          tone={verified ? "ok" : "need"}
        />
        <p role="note" className="mt-0.5 text-mut">
          {NOTES[opportunity.confidence]}
        </p>
      </div>
      <div className="mt-4">
        <EvidenceChain opportunity={opportunity} />
      </div>
      <div className="mt-4 flex flex-wrap items-center gap-2">
        {verified && opportunity.status === "open" ? (
          <button
            type="button"
            className={buttonClass("primary")}
            disabled={!opportunity.can_negotiate || startPending}
            onClick={onStartNegotiation}
          >
            Start negotiation
          </button>
        ) : verified ? (
          negotiationId === null ? (
            <Link
              className={buttonClass("primary")}
              to="/negotiations"
              search={{ opportunityId: opportunity.id }}
            >
              Open negotiation
            </Link>
          ) : (
            <Link
              className={buttonClass("primary")}
              to="/negotiations/$id"
              params={{ id: negotiationId }}
            >
              Open negotiation
            </Link>
          )
        ) : (
          <Link className={buttonClass("need")} to="/review">
            {opportunity.confidence === "probable"
              ? "Check the assumption"
              : "Open in Check"}
          </Link>
        )}
        {opportunity.item === null ? null : (
          <>
            <Link
              className={buttonClass("secondary")}
              to="/compare"
              search={{ itemId: opportunity.item.id }}
            >
              Quote comparison
            </Link>
            <Link
              className={buttonClass("secondary")}
              to="/items/$id"
              params={{ id: opportunity.item.id }}
            >
              Price history
            </Link>
          </>
        )}
        <button
          type="button"
          className={buttonClass("ghost")}
          disabled={opportunity.status === "dismissed" || dismissPending}
          onClick={() => {
            setDismissOpen(true);
          }}
        >
          Dismiss
        </button>
      </div>
      {blockReason === null ? null : (
        <p className="mt-1.5 text-[11px] text-mut">{blockReason}</p>
      )}
      {dismissOpen ? (
        <div className="mt-3 flex max-w-xl animate-fade flex-wrap items-end gap-2 border-t border-line pt-3 text-xs">
          <label className="grid min-w-64 flex-1 gap-1 text-[11px] text-dim">
            Dismiss reason
            <input
              aria-label="Dismiss reason"
              className="rounded-md border border-line bg-bg px-2 py-1 text-xs text-fg"
              value={reason}
              onChange={(event) => {
                setReason(event.target.value);
              }}
            />
          </label>
          <button
            type="button"
            className={buttonClass("danger")}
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
