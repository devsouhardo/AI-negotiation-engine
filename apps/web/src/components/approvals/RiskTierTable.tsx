import type { ReactElement } from "react";

import type { components } from "@/api/types";

type Policy = components["schemas"]["NegotiationPolicyRead"];
type RiskTier = components["schemas"]["RiskTier"];

type RiskTierRow = {
  tier: RiskTier;
  action: string;
  text: string;
  className: string;
};

export type RiskTierTableProps = {
  policy: Policy;
};

const TIER_TEXT: Record<RiskTier, string> = {
  low: "Clarification, information request, RFQ issue",
  medium: "Ordinary price or delivery ask within concession limit",
  high: "Strategic supplier, contract clause, or larger spend",
  critical: "Contract change, volume commitment, or other critical action",
};

const TIER_CLASSES: Record<RiskTier, string> = {
  low: "border-ok text-ok",
  medium: "border-warn text-warn",
  high: "border-bad text-bad",
  critical: "border-bad text-bad",
};

function rows(policy: Policy): RiskTierRow[] {
  return [
    {
      tier: "low",
      action: policy.auto_send_low_risk
        ? "Auto-send permitted"
        : "Buyer approval",
      text: TIER_TEXT.low,
      className: TIER_CLASSES.low,
    },
    {
      tier: "medium",
      action: policy.medium_requires_approval
        ? "Buyer or admin"
        : "Auto-send permitted",
      text: TIER_TEXT.medium,
      className: TIER_CLASSES.medium,
    },
    {
      tier: "high",
      action: "Admin approval required",
      text: TIER_TEXT.high,
      className: TIER_CLASSES.high,
    },
    {
      tier: "critical",
      action: "Admin approval mandatory",
      text: TIER_TEXT.critical,
      className: TIER_CLASSES.critical,
    },
  ];
}

export function RiskTierTable({ policy }: RiskTierTableProps): ReactElement {
  return (
    <section aria-labelledby="risk-tier-heading" className="mt-8">
      <h2
        id="risk-tier-heading"
        className="text-xs font-semibold uppercase tracking-wide"
      >
        Risk tier policy
      </h2>
      {/* Focusable so a keyboard can scroll the table sideways (axe scrollable-region-focusable). */}
      <div
        className="mt-2 overflow-x-auto"
        tabIndex={0}
        aria-label="Risk tier policy"
      >
        <table className="w-full border-collapse text-xs">
          <thead>
            <tr className="border-b border-line text-left text-mut">
              <th className="py-2 pr-4 font-normal">Tier</th>
              <th className="py-2 pr-4 font-normal">What triggers it</th>
              <th className="py-2 font-normal">Decision route</th>
            </tr>
          </thead>
          <tbody>
            {rows(policy).map((row) => (
              <tr key={row.tier} className="border-b border-line/60 align-top">
                <td className="py-2 pr-4">
                  <span
                    className={`inline-block border px-1.5 py-0.5 text-[11px] uppercase ${row.className}`}
                  >
                    {row.tier}
                  </span>
                </td>
                <td className="py-2 pr-4 text-mut">{row.text}</td>
                <td className="py-2">{row.action}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}
