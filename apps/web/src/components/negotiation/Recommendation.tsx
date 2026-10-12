import type { ReactElement } from "react";

import type { components } from "@/api/types";
import { formatPrice } from "@/lib/format";
import type { NegotiationActionId } from "@/lib/negotiationActions";

export type ReassessResult = components["schemas"]["ReassessmentOut"];

/** Sentences for the reason codes of `app/rules/reassess.py`. */
const REASON_SENTENCE: Record<string, string> = {
  counter_at_or_below_target: "The counter is at or below your target price.",
  counter_above_walk_away: "The counter is above your walk-away price.",
  round_cap_reached: "The round limit is reached, so no further ask is sent.",
  counter_between_target_and_walk_away:
    "The counter is between your target and walk-away prices.",
  midpoint_below_policy_floor:
    "The midpoint is below the policy floor, so the ask stays at the floor.",
  no_policy_compliant_target_at_or_below_counter:
    "No policy-compliant target exists at or below the counter.",
};

export function reasonSentence(code: string): string {
  return REASON_SENTENCE[code] ?? code.replaceAll("_", " ");
}

/** The workspace button that carries out the recommended action, if any. */
export function preselectedAction(
  result: ReassessResult | null,
): NegotiationActionId | null {
  if (result === null) return null;
  if (result.action === "accept") return "accept_counter";
  if (result.action === "ask_again") return "draft";
  return null;
}

function headline(result: ReassessResult): string {
  if (result.action === "accept") return "accept the counter";
  if (result.action === "escalate") return "escalate to a human decision";
  return result.proposed_target === null
    ? "counter again"
    : `counter again at ${formatPrice(result.proposed_target)}`;
}

export function Recommendation({
  result,
}: {
  result: ReassessResult;
}): ReactElement {
  return (
    <div data-testid="recommendation" className="mt-3 rounded-[9px] border border-line px-3 py-2.5 text-xs">
      <p className="font-semibold">Recommendation: {headline(result)}</p>
      <ul className="mt-1 list-disc pl-4 text-mut">
        {result.reasons.map((code) => (
          <li key={code}>{reasonSentence(code)}</li>
        ))}
      </ul>
    </div>
  );
}
