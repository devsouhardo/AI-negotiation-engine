import type { ReactElement } from "react";

import type { components } from "@/api/types";
import { formatNumber } from "@/lib/format";

type NegotiationPolicySummary = components["schemas"]["NegotiationPolicySummary"];
type ApprovalOut = components["schemas"]["ApprovalOut"];

function label(value: string): string {
  return value.replaceAll("_", " ");
}

/**
 * The policy summary line: the tenant's limits (`policy_summary`, from
 * `GET /negotiations/{id}`) plus, once a round has an approval, its
 * server-computed risk reasons and any policy violations. Every number here
 * is copied verbatim from the API; nothing is recalculated in the browser
 * (CLAUDE.md golden rule 2). Before an approval exists there is no
 * server-computed concession percentage or supplier score to show yet, so
 * the line states the limits only rather than inventing a number.
 */
export function PolicyLine({
  riskTier,
  policySummary,
  approval,
}: {
  riskTier: string | null;
  policySummary: NegotiationPolicySummary;
  approval?: ApprovalOut | null;
}): ReactElement {
  const violations =
    approval === null || approval === undefined
      ? []
      : ((approval.policy_result as { violations?: unknown[] } | null)
          ?.violations ?? []);

  return (
    <p data-testid="policy-line" className="text-xs text-mut">
      Policy: max concession{" "}
      <span className="text-fg">≤ {formatNumber(policySummary.max_concession_pct)}%</span>
      {" · "}terms{" "}
      <span className="text-fg">≤ Net {policySummary.payment_terms_max_days}</span>
      {" · "}supplier score{" "}
      <span className="text-fg">≥ {policySummary.min_supplier_score}</span>
      {riskTier === null ? null : (
        <>
          {" · "}risk tier{" "}
          <span
            className={
              riskTier === "high" || riskTier === "critical"
                ? "text-bad"
                : riskTier === "medium"
                  ? "text-warn"
                  : "text-ok"
            }
          >
            {riskTier}
          </span>
        </>
      )}
      {approval && approval.why_this_tier.length > 0 ? (
        <span> {"·"} {approval.why_this_tier.map(label).join(", ")}</span>
      ) : null}
      {violations.length > 0 ? (
        <span className="block text-bad">
          {violations
            .map((violation) => {
              if (typeof violation !== "object" || violation === null) return "";
              const code = (violation as { code?: unknown }).code;
              return typeof code === "string" ? label(code) : "";
            })
            .filter(Boolean)
            .join(", ")}
        </span>
      ) : null}
    </p>
  );
}
