import type { ReactElement, ReactNode } from "react";

import type { components } from "@/api/types";
import { buttonClass } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/states";

import { AutonomySelector } from "./AutonomySelector";
import { DraftImpact } from "./DraftImpact";
import { LimitsForm } from "./LimitsForm";
import { changedFields, type DraftField, type PolicyDraft } from "./policyDraft";
import { RoutingForm } from "./RoutingForm";

type Policy = components["schemas"]["NegotiationPolicyRead"];
type Impact = components["schemas"]["DraftImpactOut"];

export type PolicyScreenProps = {
  /** A line under the heading, e.g. a failed refresh. */
  notice?: ReactNode;
  policy: Policy;
  /** What the form shows: the saved values with any unsaved edits laid over them. */
  draft: PolicyDraft;
  saved: PolicyDraft;
  readOnly: boolean;
  impact: Impact[] | undefined;
  impactPending: boolean;
  impactError: string | null;
  saving: boolean;
  saveError: string | null;
  onDraftChange: <K extends DraftField>(field: K, value: PolicyDraft[K]) => void;
  onDiscard: () => void;
  onSave: () => void;
};

const PANELS = "mt-4 grid items-start gap-4 lg:grid-cols-[1.25fr_1fr]";
const PANEL = "rounded-[10px] border border-line px-3.5 py-3";
const PANEL_HEADING = "mb-1.5 text-[12.5px] font-semibold";

/** The title and its line, with the save controls beside them when there are any. */
export function PolicyHeading({ actions }: { actions?: ReactNode }): ReactElement {
  return (
    <div className="flex flex-wrap items-end justify-between gap-x-4 gap-y-2">
      <div>
        <h1 className="text-lg font-semibold">Negotiation policy</h1>
        <p className="mt-0.5 text-xs text-mut">
          Hard limits for every ask. APRON checks each draft against them before anyone sees it; the AI cannot
          change them.
        </p>
      </div>
      {actions}
    </div>
  );
}

/** Both panels in their final shape (six limits; four tiers and five levels) while the policy loads. */
export function PolicySkeleton(): ReactElement {
  return (
    <div className="max-w-5xl">
      <PolicyHeading />
      <div role="status" aria-label="Loading policy" className={PANELS}>
        {[6, 9].map((rows, panel) => (
          <div key={panel} className={PANEL}>
            <Skeleton className="mb-2 h-3 w-24" />
            {Array.from({ length: rows }, (_, row) => (
              <div key={row} className="flex items-center justify-between gap-4 border-b border-[#141414] py-3">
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
  notice,
  policy,
  draft,
  saved,
  readOnly,
  impact,
  impactPending,
  impactError,
  saving,
  saveError,
  onDraftChange,
  onDiscard,
  onSave,
}: PolicyScreenProps): ReactElement {
  const changes = changedFields(draft, saved);
  const limitsChanged = changes.some((field) => field !== "autonomy_level");
  return (
    <div className="max-w-5xl">
      <PolicyHeading
        actions={
          readOnly ? null : (
            <div className="flex flex-wrap items-center gap-2 text-xs">
              {saveError === null ? null : (
                <span role="alert" className="text-bad">
                  {saveError}
                </span>
              )}
              {changes.length === 0 ? null : (
                <>
                  <span className="text-mut">
                    {changes.length} {changes.length === 1 ? "change" : "changes"} not saved
                  </span>
                  <button type="button" disabled={saving} onClick={onDiscard} className={buttonClass("ghost")}>
                    Discard
                  </button>
                </>
              )}
              <button
                type="button"
                disabled={changes.length === 0 || saving}
                onClick={onSave}
                className={buttonClass("primary")}
              >
                Save
              </button>
            </div>
          )
        }
      />
      {notice}
      {readOnly ? (
        <p className="mt-3 border-l-2 border-[#444] bg-[#0a0a0a] px-2.5 py-[7px] text-xs text-mut">
          Only an admin can change policy. You can see every limit.
        </p>
      ) : null}
      <div className={PANELS}>
        <section aria-labelledby="policy-limits-heading" className={PANEL}>
          <h2 id="policy-limits-heading" className={PANEL_HEADING}>
            Limits
          </h2>
          <LimitsForm
            draft={draft}
            saved={saved}
            currency={policy.base_currency}
            readOnly={readOnly}
            onChange={onDraftChange}
          />
        </section>
        <section aria-labelledby="policy-approves-heading" className={PANEL}>
          <h2 id="policy-approves-heading" className={PANEL_HEADING}>
            Who approves
          </h2>
          <RoutingForm draft={draft} readOnly={readOnly} onChange={onDraftChange} />
          <h2 className={`${PANEL_HEADING} mt-3.5`}>How much APRON does alone</h2>
          <AutonomySelector
            level={draft.autonomy_level}
            options={policy.autonomy_options}
            readOnly={readOnly}
            onSelect={(level) => {
              onDraftChange("autonomy_level", level);
            }}
          />
        </section>
      </div>
      <div className="mt-4">
        <DraftImpact impact={impact} pending={impactPending} error={impactError} unsaved={limitsChanged} />
      </div>
    </div>
  );
}
