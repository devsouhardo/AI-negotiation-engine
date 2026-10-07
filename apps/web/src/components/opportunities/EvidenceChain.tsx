import type { ReactElement } from "react";

import type { components } from "@/api/types";
import { formatMoney, formatNumber } from "@/lib/format";

type Opportunity = components["schemas"]["OpportunityDetailOut"];
type Evidence = components["schemas"]["EvidenceItemOut"];

function summaryText(item: Evidence | undefined): string {
  if (item === undefined) return "not available";
  const summary = item.source_summary;
  const value =
    summary["normalized_unit_price"] ??
    summary["landed_unit_price"] ??
    summary["quoted_price"];
  if (typeof value === "string" || typeof value === "number")
    return String(value);
  return item.quoted_text;
}

export function EvidenceChain({
  opportunity,
}: {
  opportunity: Opportunity;
}): ReactElement {
  const baseline = opportunity.evidence_chain.find(
    (item) => item.role === "baseline",
  );
  const alternative = opportunity.evidence_chain.find(
    (item) => item.role === "quote",
  );
  const savings =
    opportunity.confidence === "unverified" ||
    opportunity.identified_savings === null
      ? "not shown"
      : formatMoney(opportunity.identified_savings, opportunity.currency);

  return (
    <section aria-labelledby="evidence-chain-heading">
      <h3
        id="evidence-chain-heading"
        className="text-xs font-semibold uppercase tracking-wide"
      >
        Evidence chain
      </h3>
      <div className="mt-2 grid gap-2 text-xs sm:grid-cols-4">
        <div className="border border-line p-2">
          <strong className="block text-mut">Baseline</strong>
          <span>{summaryText(baseline)}</span>
        </div>
        <div className="border border-line p-2">
          <strong className="block text-mut">Alternative (landed)</strong>
          <span>{summaryText(alternative)}</span>
        </div>
        <div className="border border-line p-2">
          <strong className="block text-mut">Volume</strong>
          <span>{formatNumber(opportunity.annual_volume)}</span>
        </div>
        <div className="border border-line p-2">
          <strong className="block text-mut">Savings /yr</strong>
          <span>{savings}</span>
        </div>
      </div>
      <ol
        data-testid="evidence-chain"
        className="mt-4 list-decimal space-y-2 pl-5 text-xs"
      >
        {opportunity.evidence_chain.map((item) => (
          <li key={item.evidence_id}>{item.quoted_text}</li>
        ))}
      </ol>
    </section>
  );
}
