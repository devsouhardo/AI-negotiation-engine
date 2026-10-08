import type { ReactElement } from "react";

import type { components } from "@/api/types";

import { AutonomySelector } from "./AutonomySelector";
import { DraftImpact } from "./DraftImpact";
import { LimitsForm } from "./LimitsForm";
import type { DraftField, PolicyDraft } from "./policyDraft";
import { RoutingForm } from "./RoutingForm";

type Policy = components["schemas"]["NegotiationPolicyRead"];
type Impact = components["schemas"]["DraftImpactOut"];

export type PolicyScreenProps = {
  policy: Policy;
  draft?: PolicyDraft;
  readOnly: boolean;
  impact: Impact[] | undefined;
  impactPending?: boolean;
  dirty?: boolean;
  saving?: boolean;
  saveError: string | null;
  onDraftChange: <K extends DraftField>(field: K, value: PolicyDraft[K]) => void;
  onSave: () => void;
  onSelectLevel: (level: number) => void;
};

export function PolicyScreen({
  policy,
  draft,
  readOnly,
  impact,
  impactPending = false,
  dirty = false,
  saving = false,
  saveError,
  onDraftChange,
  onSave,
  onSelectLevel,
}: PolicyScreenProps): ReactElement {
  const values: PolicyDraft = draft ?? {
    max_concession_pct: Math.round(Number(policy.max_concession_pct)),
    min_supplier_score: policy.min_supplier_score,
    spend_high_threshold: Math.round(Number(policy.spend_high_threshold)),
    payment_terms_max_days: policy.payment_terms_max_days,
    allow_volume_commitments: policy.allow_volume_commitments,
    auto_send_low_risk: policy.auto_send_low_risk,
    medium_requires_approval: policy.medium_requires_approval,
  };
  return (
    <div className="max-w-5xl">
      <h1 className="text-lg font-semibold mb-1">Negotiation policy</h1>
      <p className="text-xs text-mut mb-4">
        Inputs to the policy engine. The model never sees these as instructions it could argue
        with; they are checks applied to its output.
      </p>
      {readOnly ? (
        <p className="text-xs text-warn mb-4">Read-only: only an admin can change policy.</p>
      ) : null}
      <div className="grid gap-6 md:grid-cols-2">
        <section className="border border-line p-4">
          <h2 className="font-semibold text-sm mb-3">Limits</h2>
          <LimitsForm
            draft={values}
            currency={policy.base_currency}
            readOnly={readOnly}
            onChange={onDraftChange}
          />
        </section>
        <section className="border border-line p-4">
          <h2 className="font-semibold text-sm mb-3">Approval routing</h2>
          <RoutingForm draft={values} readOnly={readOnly} onChange={onDraftChange} />
          <h2 className="font-semibold text-sm mt-5 mb-3">Autonomy level</h2>
          <AutonomySelector
            level={policy.autonomy_level}
            options={policy.autonomy_options}
            readOnly={readOnly}
            onSelect={onSelectLevel}
          />
          <p className="text-xs text-dim mt-2">
            Level 3 unlocks only after production gates pass: 100% evidence traceability, zero
            unauthorized actions in adversarial tests.
          </p>
        </section>
      </div>
      {readOnly ? null : (
        <div className="mt-4 flex items-center gap-3">
          <button
            type="button"
            disabled={!dirty || saving}
            onClick={onSave}
            className="border border-fg px-3 py-1 text-xs disabled:opacity-50"
          >
            Save
          </button>
          {saveError === null ? null : (
            <span role="alert" className="text-xs text-bad">
              {saveError}
            </span>
          )}
        </div>
      )}
      <div className="mt-6 border border-line p-4">
        <DraftImpact impact={impact} pending={impactPending} />
        <p className="text-xs text-dim mt-3">
          Try: set max concession to 5% and open the Meridian draft. A 6.8% ask fails policy and
          cannot be submitted.
        </p>
      </div>
    </div>
  );
}
