import type { components } from "@/api/types";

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
  | "draft"
  | "submit"
  | "try_fabricated_number"
  | "remove_unsourced_claim"
  | "approve"
  | "reject"
  | "open_approvals"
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
  /** `firewall_result.ok` of the current round's outbound message, or null before a draft exists. */
  firewallOk: boolean | null;
  firewallReasons?: ReadonlyArray<string>;
  /** The current round's approval status, or null when no approval has been requested yet. */
  approvalStatus: ApprovalStatus | null;
  /** True only outside production (dev-only demo affordances, never shipped to buyers in prod). */
  simulationEnabled: boolean;
  /** True once Copy mailto has prepared the round's send attempt; mark-sent 409s before that. */
  sendPrepared?: boolean;
  /** True while the draft_ask job writes the next ask; a second request would 409. */
  drafting?: boolean;
};

/**
 * Pure map from `(state, role, allowed_actions, firewall ok, approval status)`
 * to the buttons the workspace shows (plan issue #261). This never re-derives
 * a permission the server did not grant: approve and reject only appear when
 * the pending approval's own `allowed_actions` already includes them, exactly
 * as the approvals screen does (CLAUDE.md golden rule 2 -- the browser never
 * decides policy or permission on its own).
 */
export function negotiationActions(
  input: NegotiationActionsInput,
): NegotiationActionSpec[] {
  const {
    state,
    allowedActions,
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
                reason: "Copy the mailto draft first",
              },
        );
      } else {
        if (allowedActions.includes("approve")) {
          specs.push({ id: "approve", disabled: false });
        }
        if (allowedActions.includes("reject")) {
          specs.push({ id: "reject", disabled: false });
        }
        specs.push({ id: "open_approvals", disabled: false });
      }
      break;
    }
    case "COUNTER":
      specs.push({ id: "reassess", disabled: false });
      specs.push({ id: "accept_counter", disabled: false });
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
