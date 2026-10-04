import type { ReactElement } from "react";

import type { components } from "@/api/types";
import { ConfidenceBadge } from "@/components/opportunities/ConfidenceBadge";
import { formatSavings } from "@/lib/format";

type Opportunity = components["schemas"]["OpportunityOut"];

export function TopOpportunities({
  opportunities,
  loading = false,
  error,
}: {
  opportunities: readonly Opportunity[];
  loading?: boolean;
  error?: string;
}): ReactElement {
  return (
    <section aria-labelledby="top-opportunities-heading">
      <h2 id="top-opportunities-heading" className="mb-2 text-sm font-medium">
        Top opportunities
      </h2>
      {loading ? <p className="text-xs text-mut">Loading opportunities</p> : null}
      {error ? (
        <p role="alert" className="text-xs text-bad">
          {error}
        </p>
      ) : null}
      {!loading && error === undefined && opportunities.length === 0 ? (
        <p className="text-xs text-mut">No open opportunities.</p>
      ) : null}
      {opportunities.length > 0 ? (
        <ul className="divide-y divide-line/60 border-y border-line">
          {opportunities.map((opportunity) => (
            <li key={opportunity.id}>
              <a
                href={`/opportunities?id=${encodeURIComponent(opportunity.id)}`}
                className="grid grid-cols-[minmax(0,1fr)_auto_auto] items-center gap-3 py-2 text-xs hover:bg-sur"
              >
                <span className="break-words">{opportunity.title}</span>
                <ConfidenceBadge confidence={opportunity.confidence} />
                <span className="whitespace-nowrap text-right font-mono tabular-nums">
                  {opportunity.identified_savings === null
                    ? "not shown"
                    : `${formatSavings(opportunity.identified_savings)} ${opportunity.currency} /yr`}
                </span>
              </a>
            </li>
          ))}
        </ul>
      ) : null}
    </section>
  );
}
