import type { ReactElement } from "react";

import type { components } from "@/api/types";
import { buttonClass } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/states";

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

/** The title and its one line, shown at once while the policy loads. */
export function PolicyHeading(): ReactElement {
  return (
    <>
      <h1 className="text-lg font-semibold mb-1">Negotiation policy</h1>
      <p className="text-xs text-mut mb-4">
        Hard limits for every ask. APRON checks each AI draft against them before
        anyone sees it; the AI cannot change or argue with them.
      </p>
    </>
  );
}

/** Both panels in their final shape: four limits, four routing rows, the levels. */
export function PolicySkeleton(): ReactElement {
  return (
    <div className="max-w-5xl">
      <PolicyHeading />
      <div role="status" aria-label="Loading policy" className="grid gap-6 md:grid-cols-2">
        {[6, 8].map((rows, panel) => (
          <div key={panel} className="border border-line p-4">
            <Skeleton className="mb-4 h-3 w-24" />
            {Array.from({ length: rows }, (_, row) => (
              <div key={row} className="flex items-center justify-between gap-4 py-2">
                <Skeleton className="h-2.5 w-1/2" />
                <Skeleton className="h-2.5 w-1/4" />
              </div>
            ))}
          </div>
        ))}
      </div>
    </div>
  );
}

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
      <PolicyHeading />
      {readOnly ? (
        <p className="text-xs text-mut mb-4">Read-only: only an admin can change policy.</p>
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
          <h2 className="font-semibold text-sm mb-3">Who approves</h2>
          <RoutingForm draft={values} readOnly={readOnly} onChange={onDraftChange} />
          <h2 className="font-semibold text-sm mt-5 mb-3">How much APRON does alone</h2>
          <AutonomySelector
            level={policy.autonomy_level}
            options={policy.autonomy_options}
            readOnly={readOnly}
            onSelect={onSelectLevel}
          />
          <p className="text-xs text-dim mt-2">
            Level 3 unlocks only after the safety checks pass: every claim traced to
            its evidence, and no unauthorized action in attack tests.
          </p>
        </section>
      </div>
      {readOnly ? null : (
        <div className="mt-4 flex items-center gap-3">
          <button
            type="button"
            disabled={!dirty || saving}
            onClick={onSave}
            className={buttonClass("primary")}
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
      </div>
    </div>
  );
}
