import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { parseFirewall } from "./ClaimMarks";
import { StepStrip, replyKind, stateEntries, stepCells, type StepFacts } from "./StepStrip";
import { ADMIN, OWNER, approval, message, negotiation } from "./testFixtures";

function facts(overrides: Partial<StepFacts> = {}): StepFacts {
  return {
    negotiation: negotiation(),
    approval: null,
    outMessage: null,
    inMessage: null,
    firewall: null,
    canDecide: false,
    entries: {},
    timezone: "UTC",
    ...overrides,
  };
}

function strip(input: StepFacts): void {
  render(<StepStrip cells={stepCells(input)} reply={replyKind(input.negotiation.state, input.inMessage)} />);
}

function stateOf(step: string): string | null {
  return screen.getByTestId(`step-${step}`).getAttribute("data-state");
}

describe("StepStrip", () => {
  it("INITIATED asks a person for the target and nothing else", () => {
    strip(facts());
    expect(stateOf("target")).toBe("need");
    expect(screen.getByTestId("step-target")).toHaveTextContent("Set a target");
    for (const step of ["draft", "approve", "send", "reply", "close"]) expect(stateOf(step)).toBe("todo");
  });

  it("WAITING_APPROVAL says who acted and waits on the viewer who can decide", () => {
    const out = message();
    strip(
      facts({
        negotiation: negotiation({ state: "WAITING_APPROVAL", target_price: "4.550000" }),
        approval: approval(),
        outMessage: out,
        firewall: parseFirewall(out),
        canDecide: true,
        entries: { TARGET_SET: { at: "2026-10-11T10:05:00Z", by: "Lena Fischer" } },
      }),
    );
    expect(stateOf("target")).toBe("done");
    expect(screen.getByTestId("step-target")).toHaveTextContent("4.550 USD");
    expect(screen.getByTestId("step-target")).toHaveTextContent("Lena Fischer · Oct 11, 2026, 10:05 AM");
    expect(stateOf("draft")).toBe("done");
    expect(screen.getByTestId("step-draft")).toHaveTextContent("every number checked");
    expect(stateOf("approve")).toBe("need");
    expect(screen.getByTestId("step-approve")).toHaveTextContent("Waiting on you");
    expect(screen.getByTestId("step-approve")).toHaveAttribute("aria-current", "step");
    expect(screen.getByTestId("step-send")).toHaveTextContent("APRON never sends");
  });

  it("an approved ask moves to Send before the state leaves WAITING_APPROVAL", () => {
    strip(
      facts({
        negotiation: negotiation({ state: "WAITING_APPROVAL" }),
        approval: approval({ status: "approved", decided_by: ADMIN, decided_by_name: "Ada Admin", decided_at: "2026-10-11T12:14:00Z" }),
        outMessage: message(),
      }),
    );
    expect(stateOf("approve")).toBe("done");
    expect(screen.getByTestId("step-approve")).toHaveTextContent("Approved by Ada Admin");
    expect(stateOf("send")).toBe("need");
  });

  it("a counter is one outcome of Reply, not a step after accept", () => {
    const reply = message({
      id: "msg-in-1",
      direction: "in",
      classification: { kind: "counter", counter_price: "4.620000" },
    });
    strip(
      facts({
        negotiation: negotiation({ state: "COUNTER" }),
        approval: approval({ status: "approved" }),
        outMessage: message({ sent_at: "2026-10-11T12:20:00Z" }),
        inMessage: reply,
      }),
    );
    expect(stateOf("send")).toBe("done");
    expect(stateOf("reply")).toBe("need");
    expect(screen.getByTestId("step-reply")).toHaveTextContent("Countered at 4.620");
    const chosen = screen.getByTestId("step-reply").querySelector("[data-chosen]");
    expect(chosen).toHaveTextContent("counter");
    expect(stateOf("close")).toBe("todo");
  });

  it("closed lost after a draft shows the skipped steps as skipped", () => {
    strip(
      facts({
        negotiation: negotiation({ state: "CLOSED", closed_outcome: "lost", target_price: "4.550000" }),
        outMessage: message(),
      }),
    );
    expect(stateOf("draft")).toBe("done");
    expect(stateOf("approve")).toBe("skipped");
    expect(stateOf("close")).toBe("done");
    expect(screen.getByTestId("step-close")).toHaveTextContent("Lost");
  });

  it("a held draft is red, with how many numbers lack a source", () => {
    const out = message({
      firewall_result: { ok: false, claims: [{ text: "0.61", status: "blocked", reason: "unclaimed number" }] },
    });
    strip(facts({ negotiation: negotiation({ state: "ASK_DRAFTED" }), outMessage: out, firewall: parseFirewall(out) }));
    expect(stateOf("draft")).toBe("failed");
    expect(screen.getByTestId("step-draft")).toHaveTextContent("1 without one");
  });
});

describe("stateEntries", () => {
  it("names a person only when the API gave us the name, and APRON for its own jobs", () => {
    const row = (id: string, state: string, actorType: string, actorId: string | null, at: string) => ({
      id,
      action: "negotiation.transition",
      actor_id: actorId,
      actor_type: actorType,
      after: { state },
      before: null,
      created_at: at,
      entity_id: "neg-1",
      entity_link: null,
      entity_name: null,
      entity_type: "negotiation",
      job_id: null,
      request_id: null,
    });
    const entries = stateEntries(
      [
        row("1", "TARGET_SET", "user", OWNER, "2026-10-11T10:05:00Z"),
        row("2", "ASK_DRAFTED", "agent", "job", "2026-10-11T10:06:00Z"),
        row("3", "WAITING_APPROVAL", "user", "someone-else", "2026-10-11T10:07:00Z"),
      ],
      { [OWNER]: "Lena Fischer" },
    );
    expect(entries.TARGET_SET).toEqual({ at: "2026-10-11T10:05:00Z", by: "Lena Fischer" });
    expect(entries.ASK_DRAFTED?.by).toBe("APRON");
    expect(entries.WAITING_APPROVAL?.by).toBeNull();
  });
});
