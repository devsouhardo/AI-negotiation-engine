import { useState } from "react";
import type { ReactElement } from "react";

import type { components } from "@/api/types";
import { buttonClass } from "@/components/ui/button";

type Approval = components["schemas"]["ApprovalOut"];

export type ApprovalAction = "approve" | "reject";

export type DecisionButtonsProps = {
  approval: Approval;
  /** The server's `allowed_actions` for this viewer; nothing else enables a button. */
  allowedActions: ReadonlyArray<ApprovalAction>;
  disabledReason?: string;
  busy?: boolean;
  onDecision: (action: ApprovalAction, note?: string) => void;
};

/**
 * Reject with reason and Approve, decided in place. On a phone the two become one
 * row of large buttons (the approve card of the phone mock).
 */
export function DecisionButtons({
  approval,
  allowedActions,
  disabledReason,
  busy = false,
  onDecision,
}: DecisionButtonsProps): ReactElement {
  const [rejectOpen, setRejectOpen] = useState(false);
  const [rejectionNote, setRejectionNote] = useState("");
  const canApprove = allowedActions.includes("approve");
  const canReject = allowedActions.includes("reject");
  const disabledTitle = disabledReason ?? "This action is not allowed";
  // The phone mock's large Reject and Approve (#799); min-height does not fight the kit's padding.
  const big = "min-h-11 sm:min-h-0";

  function confirmReject(): void {
    const note = rejectionNote.trim();
    if (note === "") return;
    onDecision("reject", note);
    setRejectOpen(false);
    setRejectionNote("");
  }

  return (
    <div className="grid w-full gap-2 sm:w-auto sm:justify-items-end">
      <div className="grid grid-cols-2 gap-2 sm:flex sm:justify-end">
        <button
          type="button"
          className={`${buttonClass("danger")} ${big}`}
          disabled={!canReject || busy}
          title={canReject ? undefined : disabledTitle}
          onClick={() => {
            if (canReject) setRejectOpen(true);
          }}
        >
          Reject with reason
        </button>
        <button
          type="button"
          className={`${buttonClass("primary")} ${big}`}
          disabled={!canApprove || busy}
          title={canApprove ? undefined : disabledTitle}
          onClick={() => {
            onDecision("approve");
          }}
        >
          {busy ? "Saving" : "Approve"}
        </button>
      </div>
      {!canApprove && !canReject && disabledReason ? (
        <p className="text-[11px] text-mut">{disabledReason}</p>
      ) : null}
      {rejectOpen ? (
        <div className="grid w-full gap-2 border-l-2 border-bad pl-2 sm:min-w-64">
          <label className="grid gap-1 text-left text-[11px] text-mut">
            Rejection note
            <input
              aria-label="Rejection note"
              className="w-full rounded-md border border-line bg-bg px-2 py-1 text-xs text-fg"
              value={rejectionNote}
              onChange={(event) => {
                setRejectionNote(event.target.value);
              }}
              disabled={busy}
            />
          </label>
          <div className="flex justify-end gap-2">
            <button
              type="button"
              className={buttonClass("ghost", "sm")}
              onClick={() => {
                setRejectOpen(false);
              }}
              disabled={busy}
            >
              Cancel
            </button>
            <button
              type="button"
              className={buttonClass("danger", "sm")}
              disabled={busy || rejectionNote.trim() === ""}
              onClick={confirmReject}
            >
              Confirm reject
            </button>
          </div>
        </div>
      ) : null}
      <span className="sr-only">Decision controls for {approval.subject_summary ?? approval.subject_type}</span>
    </div>
  );
}
