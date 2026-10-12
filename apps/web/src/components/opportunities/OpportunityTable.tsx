import type { ReactElement } from "react";

import type { components } from "@/api/types";
import { StatusDot, type Tone } from "@/components/ui/status";
import { formatMoney } from "@/lib/format";

import { ConfidenceBadge } from "./ConfidenceBadge";

type Opportunity = components["schemas"]["OpportunityOut"];
type Status = components["schemas"]["OpportunityStatus"];

export const KIND_WORDS: Record<Opportunity["kind"], string> = {
  cheaper_quote: "Cheaper quote",
  contract_breach: "Contract breach",
  anomaly: "Price anomaly",
  consolidation: "Consolidation",
  terms: "Better terms",
};

const STATUS: Record<Exclude<Status, "open">, { tone: Tone; label: string }> = {
  negotiating: { tone: "work", label: "Negotiating" },
  won: { tone: "ok", label: "Won" },
  lost: { tone: "idle", label: "Lost" },
  dismissed: { tone: "idle", label: "Dismissed" },
};

export function OpportunityTable({
  opportunities,
  selectedId,
  onSelect,
}: {
  opportunities: readonly Opportunity[];
  selectedId: string | null;
  onSelect: (id: string) => void;
}): ReactElement {
  return (
    <div className="overflow-x-auto" tabIndex={0} aria-label="Opportunities">
      {/* Focusable so a keyboard can scroll the table sideways (axe scrollable-region-focusable). */}
      <table className="w-full border-collapse text-xs">
        <thead>
          <tr className="border-b border-line text-left text-[11px] text-dim">
            <th className="py-2 pr-3 font-medium">Opportunity</th>
            <th className="py-2 pr-3 font-medium">Confidence</th>
            <th className="py-2 text-right font-medium">Saving /yr</th>
          </tr>
        </thead>
        <tbody>
          {opportunities.map((opportunity) => {
            const selected = opportunity.id === selectedId;
            const savings =
              opportunity.confidence === "unverified" ||
              opportunity.identified_savings === null
                ? null
                : formatMoney(opportunity.identified_savings);
            const status =
              opportunity.status === "open" ? null : STATUS[opportunity.status];
            return (
              <tr
                key={opportunity.id}
                className={`animate-rise cursor-pointer border-b border-line/60 align-top transition-colors duration-150 hover:bg-sur ${selected ? "bg-sur2" : ""}`}
                tabIndex={0}
                aria-selected={selected}
                onClick={() => {
                  onSelect(opportunity.id);
                }}
                onKeyDown={(event) => {
                  if (event.key === "Enter" || event.key === " ") {
                    event.preventDefault();
                    onSelect(opportunity.id);
                  }
                }}
              >
                <td className="max-w-md py-2.5 pr-3">
                  <p className="font-medium">{opportunity.title}</p>
                  <p className="mt-0.5 text-[11px] text-dim">
                    {KIND_WORDS[opportunity.kind]} · {opportunity.supplier.name}
                    {status === null ? null : (
                      <>
                        {" · "}
                        <StatusDot tone={status.tone}>{status.label}</StatusDot>
                      </>
                    )}
                  </p>
                </td>
                <td className="whitespace-nowrap py-2.5 pr-3">
                  <ConfidenceBadge confidence={opportunity.confidence} />
                </td>
                <td className="whitespace-nowrap py-2.5 text-right font-mono tabular-nums">
                  {savings === null ? (
                    <span className="font-sans text-dim">not shown</span>
                  ) : (
                    savings
                  )}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
