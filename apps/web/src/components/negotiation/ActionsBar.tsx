import { useEffect, useRef } from "react";
import type { ReactElement } from "react";

import { buttonClass, type ButtonVariant } from "@/components/ui/button";
import type { NegotiationActionId, NegotiationActionSpec } from "@/lib/negotiationActions";

const LABEL: Record<NegotiationActionId, string> = {
  set_target: "Set target",
  edit_target: "Edit target",
  draft: "Draft ask",
  submit: "Submit for approval",
  try_fabricated_number: "Try adding a fabricated number",
  remove_unsourced_claim: "Remove unsourced claim",
  approve: "Approve",
  reject: "Reject with reason",
  copy_mailto: "Open in mail app",
  mark_sent: "I sent it",
  reassess: "Ask again",
  accept_counter: "Accept the counter",
  close_won: "Close as won",
  close_lost: "Close as lost",
  open_savings: "Open savings",
};

const PRIMARY: ReadonlySet<NegotiationActionId> = new Set([
  "set_target",
  "draft",
  "submit",
  "approve",
  "copy_mailto",
  "close_won",
]);

function variant(id: NegotiationActionId, emphasized: boolean): ButtonVariant {
  if (emphasized) return "primary";
  if (id === "reject") return "danger";
  if (id === "try_fabricated_number") return "ghost";
  return "secondary";
}

export type ActionsBarProps = {
  specs: ReadonlyArray<NegotiationActionSpec>;
  busy?: NegotiationActionId | null;
  /** The action a reassess recommendation points at: marked and focused. */
  preselected?: NegotiationActionId | null;
  /** Labels that carry API values, e.g. "Accept 0.468" for accept_counter. */
  labels?: Partial<Record<NegotiationActionId, string>>;
  onAction: (id: NegotiationActionId) => void;
};

/**
 * Renders exactly the buttons `negotiationActions()` returns for the
 * current state -- never a superset the browser thought up on its own.
 */
export function ActionsBar({
  specs,
  busy = null,
  preselected: wanted = null,
  labels = {},
  onAction,
}: ActionsBarProps): ReactElement | null {
  // A recommendation from an earlier state marks nothing once its button is gone.
  const preselected = specs.some((spec) => spec.id === wanted) ? wanted : null;
  const preselectedRef = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (preselected !== null) preselectedRef.current?.focus();
  }, [preselected]);
  if (specs.length === 0) return null;
  const blocked = specs.find((spec) => spec.disabled && spec.reason);
  return (
    <div className="grid justify-items-start gap-1.5">
      <div className="flex flex-wrap gap-2">
        {specs.map((spec) => {
          const isPreselected = spec.id === preselected;
          const emphasized = preselected === null ? PRIMARY.has(spec.id) : isPreselected;
          return (
            <button
              key={spec.id}
              ref={isPreselected ? preselectedRef : undefined}
              type="button"
              data-preselected={isPreselected ? "true" : undefined}
              className={buttonClass(variant(spec.id, emphasized))}
              disabled={spec.disabled || busy !== null}
              title={spec.reason}
              onClick={() => {
                onAction(spec.id);
              }}
            >
              {busy === spec.id ? "Saving" : (labels[spec.id] ?? LABEL[spec.id])}
            </button>
          );
        })}
      </div>
      {blocked ? <p className="text-[11px] text-mut">{blocked.reason}</p> : null}
    </div>
  );
}
