import { useEffect, useRef } from "react";
import type { ReactElement } from "react";

import type {
  NegotiationActionId,
  NegotiationActionSpec,
  Role,
} from "@/lib/negotiationActions";

const LABEL: Record<NegotiationActionId, string> = {
  set_target: "Set target",
  draft: "Draft ask",
  submit: "Submit for approval",
  try_fabricated_number: "Try adding a fabricated number",
  remove_unsourced_claim: "Remove unsourced claim",
  approve: "Approve",
  reject: "Reject with note",
  open_approvals: "Open approvals",
  copy_mailto: "Copy mailto",
  mark_sent: "Mark sent",
  reassess: "Reassess",
  accept_counter: "Accept counter",
  close_won: "Close and record",
  close_lost: "Close without agreement",
  open_savings: "Open savings",
};

const EMPHASIZED: ReadonlySet<NegotiationActionId> = new Set([
  "submit",
  "approve",
  "accept_counter",
  "close_won",
  "mark_sent",
  "draft",
  "reassess",
]);

export type ActionsBarProps = {
  specs: ReadonlyArray<NegotiationActionSpec>;
  role: Role;
  busy?: NegotiationActionId | null;
  /** The action a reassess recommendation points at: marked and focused. */
  preselected?: NegotiationActionId | null;
  onAction: (id: NegotiationActionId) => void;
};

/**
 * Renders exactly the buttons `negotiationActions()` returns for the
 * current state -- never a superset the browser thought up on its own.
 */
export function ActionsBar({
  specs,
  role,
  busy = null,
  preselected = null,
  onAction,
}: ActionsBarProps): ReactElement | null {
  const preselectedRef = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (preselected !== null) preselectedRef.current?.focus();
  }, [preselected]);
  if (specs.length === 0) return null;
  return (
    <div className="mt-3 flex flex-wrap items-center gap-2">
      {specs.map((spec) => {
        const label =
          spec.id === "approve" ? `Approve as ${role}` : LABEL[spec.id];
        const isPreselected = spec.id === preselected;
        const emphasized =
          preselected === null ? EMPHASIZED.has(spec.id) : isPreselected;
        return (
          <button
            key={spec.id}
            ref={isPreselected ? preselectedRef : undefined}
            type="button"
            data-preselected={isPreselected ? "true" : undefined}
            className={
              emphasized
                ? "border border-fg bg-fg px-2 py-1 text-xs text-bg disabled:cursor-not-allowed disabled:opacity-40"
                : "border border-line px-2 py-1 text-xs hover:border-fg disabled:cursor-not-allowed disabled:opacity-40"
            }
            disabled={spec.disabled || busy !== null}
            title={spec.reason}
            onClick={() => {
              onAction(spec.id);
            }}
          >
            {busy === spec.id ? "Saving" : label}
          </button>
        );
      })}
      {specs.some((spec) => spec.disabled && spec.reason) ? (
        <p role="alert" className="w-full text-[11px] text-bad">
          {specs.find((spec) => spec.disabled && spec.reason)?.reason}
        </p>
      ) : null}
    </div>
  );
}
