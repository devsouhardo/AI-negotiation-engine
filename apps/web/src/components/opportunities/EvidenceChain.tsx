import { Link } from "@tanstack/react-router";
import type { ReactElement } from "react";

import type { components } from "@/api/types";
import { formatMoney, formatNumber, formatPrice } from "@/lib/format";

type Opportunity = components["schemas"]["OpportunityDetailOut"];
type Evidence = components["schemas"]["EvidenceItemOut"];

const ROLE_WORDS: Record<Evidence["role"], string> = {
  baseline: "What you pay now",
  quote: "The quote",
  contract: "Contract",
  assumption: "Assumption",
  calc: "The math",
  acceptance: "Supplier accepted",
  realization: "Realized on an invoice",
};

/** The price an evidence row stands for, as the API stored it. */
function summaryPrice(item: Evidence | undefined): string {
  if (item === undefined) return "not available";
  const summary = item.source_summary;
  const value =
    summary["normalized_unit_price"] ??
    summary["landed_unit_price"] ??
    summary["quoted_price"];
  if (typeof value === "string") return formatPrice(value);
  if (typeof value === "number") return formatPrice(String(value));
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
  const facts = [
    ["What you pay now", summaryPrice(baseline)],
    ["Alternative, landed", summaryPrice(alternative)],
    ["Volume a year", formatNumber(opportunity.annual_volume)],
    ["Saving a year", savings],
  ] as const;

  return (
    <section aria-labelledby="evidence-chain-heading">
      <h3
        id="evidence-chain-heading"
        className="text-[11px] font-medium text-dim"
      >
        Evidence chain
      </h3>
      <dl className="mt-2 grid grid-cols-2 gap-x-4 gap-y-2 text-xs sm:grid-cols-4">
        {facts.map(([label, value]) => (
          <div key={label}>
            <dt className="text-[11px] text-dim">{label}</dt>
            <dd className="mt-0.5 font-mono tabular-nums">{value}</dd>
          </div>
        ))}
      </dl>
      <ol
        data-testid="evidence-chain"
        className="mt-4 border-l border-line text-xs"
      >
        {opportunity.evidence_chain.map((item) => (
          <li key={item.evidence_id} className="py-1.5 pl-3">
            <p className="text-[11px] text-dim">
              {ROLE_WORDS[item.role]}
              {item.page === null ? "" : ` · page ${item.page.toString()}`}
              {item.document_id === null ? null : (
                <>
                  {" · "}
                  <Link
                    className="text-mut underline hover:text-fg"
                    to="/documents"
                    search={{ highlight: item.document_id }}
                  >
                    Open document
                  </Link>
                </>
              )}
            </p>
            <p className="mt-0.5">{item.quoted_text}</p>
          </li>
        ))}
      </ol>
    </section>
  );
}
