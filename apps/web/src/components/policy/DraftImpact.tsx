import { Link } from "@tanstack/react-router";
import type { ReactElement } from "react";

import type { components } from "@/api/types";
import { StatusDot } from "@/components/ui/status";
import { formatNumber } from "@/lib/format";
import { reasonText } from "@/lib/reasonCodes";

type Impact = components["schemas"]["DraftImpactOut"];
type Violation = components["schemas"]["ViolationOut"];

export type DraftImpactProps = {
  impact: Impact[] | undefined;
  /** Why the last check failed, or null. */
  error: string | null;
  /** Whether the check ran against limits that are not saved yet. */
  unsaved: boolean;
};

/** "above the 5% limit" for the concession, else the rule's sentence in lower case. */
function why(violation: Violation): string {
  if (violation.code === "concession_exceeds_limit" && violation.limit !== null) {
    return `above the ${formatNumber(String(violation.limit))}% limit`;
  }
  const text = reasonText(violation.code);
  return `${text.charAt(0).toLowerCase()}${text.slice(1)}`.replace(/\.$/u, "");
}

/** What the limits on screen would do to every open ask; the verdict comes from the API's dry run. */
export function DraftImpact({ impact, error, unsaved }: DraftImpactProps): ReactElement {
  return (
    <section
      aria-labelledby="draft-impact-heading"
      data-testid="draft-impact"
      className="rounded-[10px] border border-line px-3.5 py-3 text-xs"
    >
      <div className="mb-1.5 flex flex-wrap items-baseline justify-between gap-x-3">
        <h2 id="draft-impact-heading" className="text-[12.5px] font-semibold">
          Effect on open drafts
        </h2>
        {impact === undefined || impact.length === 0 ? null : (
          <span className="text-[11px] text-dim">
            {unsaved ? "checked against your unsaved limits" : "checked against the saved limits"}
          </span>
        )}
      </div>
      {error === null ? null : <p className="mb-1.5 text-bad">{error}</p>}
      {impact === undefined ? (
        // Also covers the debounce before the first check, so the panel is never blank.
        error === null ? <StatusDot tone="work">Checking open drafts against these limits</StatusDot> : null
      ) : impact.length === 0 ? (
        <p className="text-mut">
          No open drafts yet. Once APRON drafts an ask, changing a limit here shows whether it would still pass.
        </p>
      ) : (
        <ul>
          {impact.map((row) => (
            <li
              key={row.negotiation_id}
              data-testid={`draft-impact-${row.negotiation_id}`}
              className="flex flex-wrap items-center gap-x-3 gap-y-1 border-b border-[#161616] py-[7px] last:border-b-0"
            >
              <Link
                to="/negotiations/$id"
                params={{ id: row.negotiation_id }}
                className="min-w-0 hover:underline sm:w-[340px]"
              >
                {row.supplier_name} · {row.item_name}
              </Link>
              <span className="font-mono text-mut">
                {row.concession_pct === null ? "no reference price" : `${formatNumber(row.concession_pct)}% ask`}
              </span>
              {row.ok ? (
                <StatusDot tone="ok">passes</StatusDot>
              ) : (
                <StatusDot tone="bad">would fail: {row.violations.map(why).join("; ")}</StatusDot>
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
