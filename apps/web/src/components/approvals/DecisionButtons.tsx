import { useState } from "react";
import type { ReactElement } from "react";

import type { components } from "@/api/types";

type Approval = components["schemas"]["ApprovalOut"];

export type ApprovalAction = "approve" | "reject";

export type DecisionButtonsProps = {
  approval: Approval;
  allowedActions: ReadonlyArray<ApprovalAction>;
  disabledReason?: string;
  busy?: boolean;
  onDecision: (action: ApprovalAction, note?: string) => void;
};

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

  function reject(): void {
    if (!canReject) return;
    setRejectOpen(true);
  }

  function confirmReject(): void {
    const note = rejectionNote.trim();
    if (note === "") return;
    onDecision("reject", note);
    setRejectOpen(false);
    setRejectionNote("");
  }

  return (
    <div className="grid justify-items-end gap-2">
      <div className="flex flex-wrap justify-end gap-2">
        <button
          type="button"
          className="border border-fg bg-fg px-2 py-1 text-xs text-bg hover:bg-bg hover:text-fg disabled:cursor-not-allowed disabled:opacity-40"
          disabled={!canApprove || busy}
          title={canApprove ? undefined : disabledTitle}
          onClick={() => {
            onDecision("approve");
          }}
        >
          {busy ? "Saving" : "Approve"}
        </button>
        <button
          type="button"
          className="border border-line px-2 py-1 text-xs text-fg hover:border-fg disabled:cursor-not-allowed disabled:opacity-40"
          disabled={!canReject || busy}
          title={canReject ? undefined : disabledTitle}
          onClick={reject}
        >
          Reject
        </button>
      </div>
      {rejectOpen ? (
        <div className="grid w-full min-w-48 gap-2 border-l-2 border-bad pl-2">
          <label className="grid gap-1 text-left text-[11px] text-mut">
            Rejection note
            <input
              aria-label="Rejection note"
              className="w-full border border-line bg-bg px-2 py-1 text-xs text-fg"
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
              className="px-2 py-1 text-xs text-mut underline hover:text-fg disabled:cursor-not-allowed disabled:opacity-40"
              onClick={() => {
                setRejectOpen(false);
              }}
              disabled={busy}
            >
              Cancel
            </button>
            <button
              type="button"
              className="border border-bad px-2 py-1 text-xs text-bad hover:bg-bad hover:text-bg disabled:cursor-not-allowed disabled:opacity-40"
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
