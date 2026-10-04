import type { ReactElement } from "react";

import type { components } from "@/api/types";
import { formatSavings } from "@/lib/format";

import { ConfidenceBadge } from "./ConfidenceBadge";

type Opportunity = components["schemas"]["OpportunityOut"];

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
    <div
      className="overflow-x-auto border border-line"
      tabIndex={0}
      aria-label="Opportunities"
    >
      {/* Focusable so a keyboard can scroll the table sideways (axe scrollable-region-focusable). */}
      <table className="w-full border-collapse text-xs">
        <thead>
          <tr className="border-b border-line text-left text-mut">
            <th className="px-3 py-2 font-normal">ID</th>
            <th className="px-3 py-2 font-normal">Opportunity</th>
            <th className="px-3 py-2 font-normal">Type</th>
            <th className="px-3 py-2 font-normal">Conf.</th>
            <th className="px-3 py-2 text-right font-normal">Est. /yr</th>
          </tr>
        </thead>
        <tbody>
          {opportunities.map((opportunity) => {
            const selected = opportunity.id === selectedId;
            const savings =
              opportunity.confidence === "unverified" ||
              opportunity.identified_savings === null
                ? null
                : formatSavings(opportunity.identified_savings);
            return (
              <tr
                key={opportunity.id}
                className={`cursor-pointer border-b border-line/60 align-top hover:bg-line ${selected ? "bg-line" : ""}`}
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
                <td className="whitespace-nowrap px-3 py-3 font-mono text-[11px] text-mut">
                  {opportunity.id.slice(0, 8)}
                </td>
                <td className="max-w-md px-3 py-3">
                  {opportunity.title}
                  {opportunity.status === "won" ? (
                    <span className="ml-2 border border-ok px-1 py-0.5 text-[10px] text-ok">
                      closed won
                    </span>
                  ) : null}
                </td>
                <td className="whitespace-nowrap px-3 py-3 text-mut">
                  {opportunity.kind.replaceAll("_", " ")}
                </td>
                <td className="whitespace-nowrap px-3 py-3">
                  <ConfidenceBadge confidence={opportunity.confidence} />
                </td>
                <td className="whitespace-nowrap px-3 py-3 text-right">
                  {savings === null ? (
                    <span className="text-dim">not shown</span>
                  ) : (
                    <span>{savings}</span>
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
