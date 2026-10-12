import type { components } from "@/api/types";

type Policy = components["schemas"]["NegotiationPolicyRead"];
type PolicyUpdate = components["schemas"]["NegotiationPolicyUpdate"];

/** The form's editable values. Ranges are integers; the API takes them as Decimal strings. */
export type PolicyDraft = {
  max_concession_pct: number;
  min_supplier_score: number;
  spend_high_threshold: number;
  payment_terms_max_days: number;
  allow_volume_commitments: boolean;
  auto_send_low_risk: boolean;
  medium_requires_approval: boolean;
  /** Saved through `PUT /settings`, not `PUT /policy`. */
  autonomy_level: number;
};

export type DraftField = keyof PolicyDraft;

export function toDraft(policy: Policy): PolicyDraft {
  return {
    max_concession_pct: Math.round(Number(policy.max_concession_pct)),
    min_supplier_score: policy.min_supplier_score,
    spend_high_threshold: Math.round(Number(policy.spend_high_threshold)),
    payment_terms_max_days: policy.payment_terms_max_days,
    allow_volume_commitments: policy.allow_volume_commitments,
    auto_send_low_risk: policy.auto_send_low_risk,
    medium_requires_approval: policy.medium_requires_approval,
    autonomy_level: policy.autonomy_level,
  };
}

/** The limits as `PUT /policy` and `POST /policy/dry-run` take them; the level is not one. */
export function policyBody(draft: PolicyDraft): PolicyUpdate {
  return {
    max_concession_pct: String(draft.max_concession_pct),
    min_supplier_score: draft.min_supplier_score,
    spend_high_threshold: String(draft.spend_high_threshold),
    payment_terms_max_days: draft.payment_terms_max_days,
    allow_volume_commitments: draft.allow_volume_commitments,
    auto_send_low_risk: draft.auto_send_low_risk,
    medium_requires_approval: draft.medium_requires_approval,
  };
}

/** Every field whose draft value differs from the saved one, in form order. */
export function changedFields(draft: PolicyDraft, saved: PolicyDraft): DraftField[] {
  return (Object.keys(draft) as DraftField[]).filter((key) => draft[key] !== saved[key]);
}
