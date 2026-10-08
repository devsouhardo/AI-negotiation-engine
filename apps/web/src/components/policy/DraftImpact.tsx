import type { ReactElement } from "react";

import type { components } from "@/api/types";
import { formatNumber } from "@/lib/format";
import { reasonText } from "@/lib/reasonCodes";

type Impact = components["schemas"]["DraftImpactOut"];

export type DraftImpactProps = {
  impact: Impact[] | undefined;
  pending: boolean;
};

/** What the unsaved limits would do to every open ask; the verdict comes from the API's dry run. */
export function DraftImpact({ impact, pending }: DraftImpactProps): ReactElement {
  return (
    <div data-testid="draft-impact" className="text-xs">
      <h3 className="font-semibold text-sm mb-2">Effect on open drafts</h3>
      {impact === undefined ? (
        <p className="text-mut">{pending ? "Checking open drafts" : "No dry run yet"}</p>
      ) : impact.length === 0 ? (
        <p className="text-mut">No open ask to check.</p>
      ) : (
        <ul className="space-y-1">
          {impact.map((row) => (
            <li key={row.negotiation_id} data-testid={`draft-impact-${row.negotiation_id}`}>
              <a href={`/negotiations/${row.negotiation_id}`} className="underline">
                {row.supplier_name}, {row.item_name}
              </a>
              : {row.concession_pct === null ? "no reference price" : `the ${formatNumber(row.concession_pct)}% ask`}{" "}
              {row.ok ? (
                <span className="text-ok">passes</span>
              ) : (
                <span className="text-bad">would fail: {row.violations.map((v) => reasonText(v.code)).join(" ")}</span>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
