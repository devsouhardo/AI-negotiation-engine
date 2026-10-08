/**
 * Sentences for the reason codes the API returns (policy violations, autonomy
 * reasons). Codes are machine identifiers; the UI shows only these sentences.
 */
const REASONS: Record<string, string> = {
  // app/rules/autonomy.py
  invalid_level: "That autonomy level does not exist.",
  gates_not_passed: "Locked until the production gates pass.",
  level_4_not_in_release: "Not available in this release.",
  // app/rules/policy.py
  supplier_score_unknown: "The supplier has no score yet.",
  supplier_score_below_min: "The supplier score is below the policy minimum.",
  reference_price_missing: "There is no reference price to measure the ask against.",
  concession_exceeds_limit: "The ask exceeds the max price concession.",
  target_below_walk_away_logic: "The target is below the walk-away price.",
  terms_exceed_max: "The payment terms exceed the policy maximum.",
  volume_commitment_not_allowed: "Policy does not allow volume commitments.",
  contract_change_not_allowed: "Policy does not allow contract changes.",
  // app/rules/normalize.py
  freight_unknown_exw: "Freight is unknown on an ex-works quote.",
};

/** A sentence for ``code``; an unmapped code gets a generic sentence, never the raw code. */
export function reasonText(code: string): string {
  return REASONS[code] ?? "Blocked by policy.";
}
