import type { ReactElement } from "react";

import type { components } from "@/api/types";

type Policy = components["schemas"]["NegotiationPolicyRead"];
type RiskTier = components["schemas"]["RiskTier"];

export type RiskTierTableProps = {
  policy: Policy;
};

const TIER_TEXT: Record<RiskTier, string> = {
  low: "Clarification, information request, RFQ issue",
  medium: "Ordinary price or delivery ask within concession limit",
  high: "Strategic supplier, contract clause, or larger spend",
  critical: "Contract change, volume commitment, or other critical action",
};

function route(tier: RiskTier, policy: Policy): string {
  switch (tier) {
    case "low":
      return policy.auto_send_low_risk ? "Auto-send permitted" : "Buyer approval";
    case "medium":
      return policy.medium_requires_approval ? "Buyer or admin" : "Auto-send permitted";
    case "high":
      return "Admin approval required";
    case "critical":
      return "Admin approval mandatory";
  }
}

const TIERS: readonly RiskTier[] = ["low", "medium", "high", "critical"];

/** Which tier needs whom, from the tenant's policy toggles. Reference beside the decisions. */
export function RiskTierTable({ policy }: RiskTierTableProps): ReactElement {
  return (
    // Focusable so a keyboard can scroll the table sideways (axe scrollable-region-focusable).
    <div className="mt-2 overflow-x-auto" tabIndex={0} aria-label="Risk tier policy">
      <table className="w-full border-collapse text-xs">
        <thead>
          <tr className="border-b border-line text-left text-dim">
            <th className="py-2 pr-4 font-normal">Tier</th>
            <th className="py-2 pr-4 font-normal">What triggers it</th>
            <th className="py-2 font-normal">Who decides</th>
          </tr>
        </thead>
        <tbody>
          {TIERS.map((tier) => (
            <tr key={tier} className="border-b border-line/60 align-top">
              <td className="py-2 pr-4 capitalize">{tier}</td>
              <td className="py-2 pr-4 text-mut">{TIER_TEXT[tier]}</td>
              <td className="py-2">{route(tier, policy)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
