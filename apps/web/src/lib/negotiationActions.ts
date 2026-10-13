import type { components } from "@/api/types";
import type { StepState, Tone } from "@/components/ui/status";

/** The ten persisted states of `Negotiation.state` (app/models/negotiation.py). */
export type NegotiationState =
  | "INITIATED"
  | "TARGET_SET"
  | "ASK_DRAFTED"
  | "WAITING_APPROVAL"
  | "SENT"
  | "SUPPLIER_RESPONSE"
  | "ACCEPT"
  | "COUNTER"
  | "REJECT"
  | "CLOSED";

export const NEGOTIATION_STATES: readonly NegotiationState[] = [
  "INITIATED",
  "TARGET_SET",
  "ASK_DRAFTED",
  "WAITING_APPROVAL",
  "SENT",
  "SUPPLIER_RESPONSE",
  "ACCEPT",
  "COUNTER",
  "REJECT",
  "CLOSED",
];

export function isNegotiationState(value: string): value is NegotiationState {
  return (NEGOTIATION_STATES as readonly string[]).includes(value);
}

export type Role = "buyer" | "admin";
export type ApprovalDecisionAction = "approve" | "reject";
export type ApprovalStatus = components["schemas"]["ApprovalStatus"];

export type NegotiationActionId =
  | "set_target"
  | "edit_target"
  | "draft"
  | "submit"
  | "try_fabricated_number"
  | "remove_unsourced_claim"
  | "approve"
  | "reject"
  | "copy_mailto"
  | "mark_sent"
  | "reassess"
  | "accept_counter"
  | "close_won"
  | "close_lost"
  | "open_savings";

export type NegotiationActionSpec = {
  id: NegotiationActionId;
  disabled: boolean;
  reason?: string;
};

export type NegotiationActionsInput = {
  state: NegotiationState;
  role: Role;
  /** The pending approval's own server-computed `allowed_actions` (empty when none is pending). */
  allowedActions: ReadonlyArray<ApprovalDecisionAction>;
  /** Why this viewer cannot decide the pending approval (`decisionAccess`), shown on the disabled buttons. */
  decisionBlockedReason?: string;
  /** `firewall_result.ok` of the current round's outbound message, or null before a draft exists. */
  firewallOk: boolean | null;
  firewallReasons?: ReadonlyArray<string>;
  /** The current round's approval status, or null when no approval has been requested yet. */
  approvalStatus: ApprovalStatus | null;
  /** True only outside production (dev-only demo affordances, never shipped to buyers in prod). */
  simulationEnabled: boolean;
  /** True once Open in mail app has prepared the round's send attempt; mark-sent 409s before that. */
  sendPrepared?: boolean;
  /** True while the draft_ask job writes the next ask; a second request would 409. */
  drafting?: boolean;
};

/**
 * Pure map from `(state, role, allowed_actions, firewall ok, approval status)`
 * to the buttons the workspace shows (plan issue #261). This never re-derives
 * a permission the server did not grant: approve and reject are enabled only
 * when the pending approval's own `allowed_actions` already includes them,
 * exactly as the approvals screen does (CLAUDE.md golden rule 2 -- the browser
 * never decides policy or permission on its own). A viewer the server says no
 * to sees them disabled, with the reason.
 */
export function negotiationActions(
  input: NegotiationActionsInput,
): NegotiationActionSpec[] {
  const {
    state,
    allowedActions,
    decisionBlockedReason = "You cannot decide this approval",
    firewallOk,
    firewallReasons = [],
    approvalStatus,
    simulationEnabled,
    sendPrepared = false,
    drafting = false,
  } = input;
  const specs: NegotiationActionSpec[] = [];

  switch (state) {
    case "INITIATED":
      specs.push({ id: "set_target", disabled: false });
      break;
    case "TARGET_SET":
      specs.push(
        drafting
          ? { id: "draft", disabled: true, reason: "The ask is being drafted" }
          : { id: "draft", disabled: false },
      );
      break;
    case "ASK_DRAFTED": {
      const ok = firewallOk === true;
      if (ok) {
        specs.push({ id: "submit", disabled: false });
        if (simulationEnabled) {
          specs.push({ id: "try_fabricated_number", disabled: false });
        }
      } else {
        specs.push({
          id: "submit",
          disabled: true,
          reason:
            firewallReasons.join("; ") ||
            "Draft is blocked by the evidence firewall",
        });
        specs.push({ id: "remove_unsourced_claim", disabled: false });
      }
      break;
    }
    case "WAITING_APPROVAL": {
      const decided = approvalStatus === "approved" || approvalStatus === "auto";
      if (decided) {
        specs.push({ id: "copy_mailto", disabled: false });
        specs.push(
          sendPrepared
            ? { id: "mark_sent", disabled: false }
            : {
                id: "mark_sent",
                disabled: true,
                reason: "Open it in your mail app first",
              },
        );
      } else {
        // Reopens the target step and withdraws this approval (#799); a buyer may, not just an approver.
        specs.push({ id: "edit_target", disabled: false });
        for (const id of ["reject", "approve"] as const) {
          specs.push(
            allowedActions.includes(id)
              ? { id, disabled: false }
              : { id, disabled: true, reason: decisionBlockedReason },
          );
        }
      }
      break;
    }
    case "COUNTER":
      specs.push({ id: "accept_counter", disabled: false });
      specs.push({ id: "reassess", disabled: false });
      specs.push({ id: "close_lost", disabled: false });
      break;
    case "ACCEPT":
      specs.push({ id: "close_won", disabled: false });
      break;
    case "REJECT":
      specs.push({ id: "close_lost", disabled: false });
      break;
    case "CLOSED":
      specs.push({ id: "open_savings", disabled: false });
      break;
    case "SENT":
    case "SUPPLIER_RESPONSE":
      break;
  }

  return specs;
}

/** The six steps a person sees, in order; the ten stored states fold into these. */
export const HUMAN_STEPS = ["target", "draft", "approve", "send", "reply", "close"] as const;
export type HumanStep = (typeof HUMAN_STEPS)[number];

export type NegotiationStepsInput = {
  state: NegotiationState;
  /** The current round's approval status, when one exists. */
  approvalStatus?: ApprovalStatus | null;
  /** The draft_ask job is writing the ask. */
  drafting?: boolean;
  /** The draft failed or the firewall blocked one of its numbers. */
  draftHeld?: boolean;
  /** CLOSED only: the furthest step reached before closing; unknown history shows as skipped. */
  reached?: HumanStep | null;
  closedOutcome?: string | null;
};

/** Where the work is: the step index and its state. Every step before it is done. */
function position(input: NegotiationStepsInput): { index: number; at: StepState } {
  const { state, approvalStatus = null, drafting = false, draftHeld = false } = input;
  switch (state) {
    case "INITIATED":
      return { index: 0, at: "need" };
    case "TARGET_SET":
      return { index: 1, at: drafting ? "current" : draftHeld ? "failed" : "need" };
    case "ASK_DRAFTED":
      return { index: 1, at: draftHeld ? "failed" : "need" };
    case "WAITING_APPROVAL":
      return approvalStatus === "approved" || approvalStatus === "auto"
        ? { index: 3, at: "need" }
        : { index: 2, at: "need" };
    case "SENT":
      return { index: 4, at: "current" };
    case "SUPPLIER_RESPONSE":
    case "COUNTER":
      return { index: 4, at: "need" };
    case "ACCEPT":
    case "REJECT":
      return { index: 5, at: "need" };
    case "CLOSED":
      return { index: HUMAN_STEPS.length, at: "done" };
  }
}

/**
 * One state per human step (Target, Draft, Approve, Send, Reply, Close) for a stored
 * negotiation state. Accept, counter and decline are three outcomes of the one Reply
 * step, never a sequence. `need` marks the step a person must act on, `current` a
 * step APRON or the supplier is working on, `failed` a held draft or a rejected ask.
 */
export function negotiationSteps(input: NegotiationStepsInput): StepState[] {
  if (input.state === "CLOSED") {
    const reached =
      input.reached != null
        ? HUMAN_STEPS.indexOf(input.reached)
        : input.closedOutcome === "won"
          ? HUMAN_STEPS.indexOf("reply")
          : -1;
    return HUMAN_STEPS.map((step, index): StepState =>
      step === "close" || index <= reached ? "done" : "skipped",
    );
  }
  const { index, at } = position(input);
  const steps = HUMAN_STEPS.map((_, step): StepState =>
    step < index ? "done" : step === index ? at : "todo",
  );
  if (input.state === "ASK_DRAFTED" && input.approvalStatus === "rejected") {
    steps[2] = "failed";
  }
  return steps;
}

export type Standing = { text: string; tone: Tone };

/** A plain sentence for where a negotiation stands, with the status color it earns. */
export function whereItStands(
  input: NegotiationStepsInput & { draftError?: string | null },
): Standing {
  const { state, approvalStatus = null, drafting = false, draftError = null } = input;
  switch (state) {
    case "INITIATED":
      return { text: "Set a target price to start", tone: "need" };
    case "TARGET_SET":
      if (drafting) return { text: "APRON is writing the ask", tone: "work" };
      if (draftError) return { text: "The draft failed, try again", tone: "bad" };
      return { text: "Target set, draft the ask", tone: "need" };
    case "ASK_DRAFTED":
      return approvalStatus === "rejected"
        ? { text: "Approval rejected, edit the draft and submit again", tone: "bad" }
        : { text: "Draft ready, check it and submit for approval", tone: "need" };
    case "WAITING_APPROVAL":
      return approvalStatus === "approved" || approvalStatus === "auto"
        ? { text: "Approved, send it from your mail app", tone: "need" }
        : { text: "Waiting for an approver", tone: "need" };
    case "SENT":
      return { text: "Sent, waiting for the supplier", tone: "work" };
    case "SUPPLIER_RESPONSE":
      return { text: "Supplier replied, confirm how APRON read it", tone: "need" };
    case "COUNTER":
      return { text: "Supplier countered, accept or ask again", tone: "need" };
    case "ACCEPT":
      return { text: "Agreed in writing, close it to record the saving", tone: "need" };
    case "REJECT":
      return { text: "Supplier declined, close it as lost", tone: "need" };
    case "CLOSED":
      return input.closedOutcome === "won"
        ? { text: "Won, the saving is in Savings", tone: "ok" }
        : { text: "Closed lost", tone: "idle" };
  }
}
