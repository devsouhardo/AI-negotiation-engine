import { describe, expect, it } from "vitest";

import {
  NEGOTIATION_STATES,
  negotiationActions,
  negotiationSteps,
  whereItStands,
  type NegotiationState,
} from "./negotiationActions";

describe("negotiationSteps", () => {
  // Target, Draft, Approve, Send, Reply, Close.
  const cases: Array<[NegotiationState, string]> = [
    ["INITIATED", "need todo todo todo todo todo"],
    ["TARGET_SET", "done need todo todo todo todo"],
    ["ASK_DRAFTED", "done need todo todo todo todo"],
    ["WAITING_APPROVAL", "done done need todo todo todo"],
    ["SENT", "done done done done current todo"],
    ["SUPPLIER_RESPONSE", "done done done done need todo"],
    ["COUNTER", "done done done done need todo"],
    ["ACCEPT", "done done done done done need"],
    ["REJECT", "done done done done done need"],
  ];

  it.each(cases)("%s folds into six steps", (state, expected) => {
    expect(negotiationSteps({ state, approvalStatus: "pending" }).join(" ")).toBe(expected);
  });

  it("covers every stored state with exactly six steps", () => {
    for (const state of NEGOTIATION_STATES) {
      expect(negotiationSteps({ state })).toHaveLength(6);
    }
  });

  it("moves to Send once the approval is decided, still WAITING_APPROVAL", () => {
    expect(negotiationSteps({ state: "WAITING_APPROVAL", approvalStatus: "approved" }).join(" ")).toBe(
      "done done done need todo todo",
    );
    expect(negotiationSteps({ state: "WAITING_APPROVAL", approvalStatus: "auto" })[3]).toBe("need");
  });

  it("shows APRON drafting, a held draft and a rejected ask", () => {
    expect(negotiationSteps({ state: "TARGET_SET", drafting: true })[1]).toBe("current");
    expect(negotiationSteps({ state: "ASK_DRAFTED", draftHeld: true })[1]).toBe("failed");
    expect(negotiationSteps({ state: "ASK_DRAFTED", approvalStatus: "rejected" })[2]).toBe("failed");
  });

  it("closes with the reached steps done and the rest skipped", () => {
    expect(negotiationSteps({ state: "CLOSED", closedOutcome: "won" }).join(" ")).toBe(
      "done done done done done done",
    );
    expect(negotiationSteps({ state: "CLOSED", closedOutcome: "lost", reached: "target" }).join(" ")).toBe(
      "done skipped skipped skipped skipped done",
    );
    expect(negotiationSteps({ state: "CLOSED", closedOutcome: "lost" }).join(" ")).toBe(
      "skipped skipped skipped skipped skipped done",
    );
  });
});

describe("whereItStands", () => {
  it("says who acts next in plain words", () => {
    expect(whereItStands({ state: "INITIATED" })).toEqual({ text: "Set a target price to start", tone: "need" });
    expect(whereItStands({ state: "TARGET_SET", drafting: true }).tone).toBe("work");
    expect(whereItStands({ state: "TARGET_SET", draftError: "Model unavailable" }).tone).toBe("bad");
    expect(whereItStands({ state: "WAITING_APPROVAL", approvalStatus: "approved" }).text).toBe(
      "Approved, send it from your mail app",
    );
    expect(whereItStands({ state: "SENT" }).tone).toBe("work");
    expect(whereItStands({ state: "CLOSED", closedOutcome: "won" }).tone).toBe("ok");
    expect(whereItStands({ state: "CLOSED", closedOutcome: "lost" }).text).toBe("Closed lost");
  });

  it("never shows a stored state code", () => {
    for (const state of NEGOTIATION_STATES) {
      expect(whereItStands({ state }).text).not.toMatch(/[A-Z]{2,}_/);
    }
  });
});

describe("negotiationActions decisions", () => {
  const pending = {
    state: "WAITING_APPROVAL",
    role: "buyer",
    firewallOk: true,
    approvalStatus: "pending",
    simulationEnabled: false,
  } as const;

  it("enables approve and reject only from the server's allowed_actions", () => {
    expect(negotiationActions({ ...pending, allowedActions: ["approve", "reject"] })).toEqual([
      { id: "edit_target", disabled: false },
      { id: "reject", disabled: false },
      { id: "approve", disabled: false },
    ]);
    expect(
      negotiationActions({ ...pending, allowedActions: [], decisionBlockedReason: "Only an admin can approve" }),
    ).toEqual([
      // The requester cannot decide their own ask, but can still take it back to the target (#799).
      { id: "edit_target", disabled: false },
      { id: "reject", disabled: true, reason: "Only an admin can approve" },
      { id: "approve", disabled: true, reason: "Only an admin can approve" },
    ]);
  });

  it("offers accept, ask again and close as lost on a counter", () => {
    const ids = negotiationActions({ ...pending, state: "COUNTER", allowedActions: [] }).map((spec) => spec.id);
    expect(ids).toEqual(["accept_counter", "reassess", "close_lost"]);
  });
});
