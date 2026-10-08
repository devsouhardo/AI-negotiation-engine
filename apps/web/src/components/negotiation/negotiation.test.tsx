import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { negotiationActions } from "@/lib/negotiationActions";

import { ActionsBar } from "./ActionsBar";
import { computeMarks, type FirewallClaim } from "./ClaimMarks";
import { Stepper } from "./Stepper";
import { SupplierReplyPanel } from "./SupplierReplyPanel";

describe("negotiation", () => {
  it("stepper marks done current and outcome colours", () => {
    const { rerender } = render(<Stepper state="SENT" />);
    expect(screen.getByTestId("step-INITIATED")).toHaveAttribute(
      "data-status",
      "done",
    );
    expect(screen.getByTestId("step-TARGET_SET")).toHaveAttribute(
      "data-status",
      "done",
    );
    expect(screen.getByTestId("step-ASK_DRAFTED")).toHaveAttribute(
      "data-status",
      "done",
    );
    expect(screen.getByTestId("step-WAITING_APPROVAL")).toHaveAttribute(
      "data-status",
      "done",
    );
    expect(screen.getByTestId("step-SENT")).toHaveAttribute(
      "data-status",
      "current",
    );
    expect(screen.getByTestId("step-CLOSED")).toHaveAttribute(
      "data-status",
      "upcoming",
    );

    rerender(<Stepper state="WAITING_APPROVAL" />);
    expect(screen.getByTestId("step-WAITING_APPROVAL").className).toContain(
      "border-warn",
    );

    rerender(<Stepper state="COUNTER" />);
    expect(screen.getByTestId("step-COUNTER").className).toContain(
      "border-warn",
    );

    rerender(<Stepper state="ACCEPT" />);
    expect(screen.getByTestId("step-ACCEPT").className).toContain(
      "border-ok",
    );

    rerender(<Stepper state="REJECT" />);
    expect(screen.getByTestId("step-REJECT").className).toContain(
      "border-bad",
    );
  });

  it("claim marks split overlapping spans and flag unclaimed numbers", () => {
    const body =
      "We pay 0.52 per glove on a landed basis, also 0.61 today.";
    const claims: FirewallClaim[] = [
      { text: "0.52 per glove", status: "ok" },
      {
        text: "per glove on a landed basis",
        status: "excluded",
        reason: "do-not-cite",
      },
      { text: "0.61", status: "blocked", reason: "unclaimed number" },
    ];

    const segments = computeMarks(body, claims);

    // Segments cover the body without overlapping.
    let cursor = 0;
    for (const segment of segments) {
      expect(segment.start).toBe(cursor);
      expect(segment.end).toBeGreaterThan(segment.start);
      cursor = segment.end;
    }
    expect(cursor).toBe(body.length);

    const ok = segments.find((segment) => segment.status === "ok");
    expect(ok?.text).toBe("0.52 per glove");

    // The overlapping tail of the excluded claim is split off, not dropped
    // and not duplicated with the "ok" claim ahead of it.
    const excluded = segments.find((segment) => segment.status === "excluded");
    expect(excluded?.text).toBe(" on a landed basis");

    const blocked = segments.find((segment) => segment.status === "blocked");
    expect(blocked?.text).toBe("0.61");
    expect(blocked?.reason).toBe("unclaimed number");
  });

  it("draft disabled while the ask is being drafted (#754)", () => {
    const base = {
      state: "TARGET_SET",
      role: "buyer",
      allowedActions: [],
      firewallOk: null,
      approvalStatus: null,
      simulationEnabled: false,
    } as const;
    expect(negotiationActions({ ...base, drafting: true })).toEqual([
      { id: "draft", disabled: true, reason: "The ask is being drafted" },
    ]);
    expect(negotiationActions(base)).toEqual([{ id: "draft", disabled: false }]);
  });

  it("submit disabled while firewall not ok with reasons", () => {
    const disabledSpecs = negotiationActions({
      state: "ASK_DRAFTED",
      role: "buyer",
      allowedActions: [],
      firewallOk: false,
      firewallReasons: ["no evidence"],
      approvalStatus: null,
      simulationEnabled: false,
    });
    const { rerender } = render(
      <ActionsBar specs={disabledSpecs} role="buyer" onAction={() => undefined} />,
    );
    expect(
      screen.getByRole("button", { name: /submit for approval/i }),
    ).toBeDisabled();
    expect(screen.getByRole("alert")).toHaveTextContent("no evidence");

    const enabledSpecs = negotiationActions({
      state: "ASK_DRAFTED",
      role: "buyer",
      allowedActions: [],
      firewallOk: true,
      approvalStatus: null,
      simulationEnabled: false,
    });
    rerender(
      <ActionsBar specs={enabledSpecs} role="buyer" onAction={() => undefined} />,
    );
    expect(
      screen.getByRole("button", { name: /submit for approval/i }),
    ).toBeEnabled();
  });

  it("actions per state and role from allowed_actions", () => {
    const buyerHighRisk = negotiationActions({
      state: "WAITING_APPROVAL",
      role: "buyer",
      allowedActions: [],
      firewallOk: true,
      approvalStatus: "pending",
      simulationEnabled: false,
    });
    expect(buyerHighRisk.some((spec) => spec.id === "approve")).toBe(false);
    expect(buyerHighRisk.some((spec) => spec.id === "reject")).toBe(false);
    expect(buyerHighRisk.some((spec) => spec.id === "open_approvals")).toBe(
      true,
    );

    const adminHighRisk = negotiationActions({
      state: "WAITING_APPROVAL",
      role: "admin",
      allowedActions: ["approve", "reject"],
      firewallOk: true,
      approvalStatus: "pending",
      simulationEnabled: false,
    });
    expect(adminHighRisk.some((spec) => spec.id === "approve")).toBe(true);
    expect(adminHighRisk.some((spec) => spec.id === "reject")).toBe(true);

    const decided = negotiationActions({
      state: "WAITING_APPROVAL",
      role: "buyer",
      allowedActions: [],
      firewallOk: true,
      approvalStatus: "approved",
      simulationEnabled: false,
    });
    expect(decided.map((spec) => spec.id)).toEqual([
      "copy_mailto",
      "mark_sent",
    ]);
  });

  it("mark sent is disabled until a prepared send exists", () => {
    const base = {
      state: "WAITING_APPROVAL" as const,
      role: "buyer" as const,
      allowedActions: [],
      firewallOk: true,
      approvalStatus: "approved" as const,
      simulationEnabled: false,
    };
    const unprepared = negotiationActions({ ...base, sendPrepared: false });
    const markUnprepared = unprepared.find((spec) => spec.id === "mark_sent");
    expect(markUnprepared?.disabled).toBe(true);
    expect(markUnprepared?.reason).toBe("Copy the mailto draft first");
    expect(
      unprepared.find((spec) => spec.id === "copy_mailto")?.disabled,
    ).toBe(false);

    const prepared = negotiationActions({ ...base, sendPrepared: true });
    expect(prepared.find((spec) => spec.id === "mark_sent")?.disabled).toBe(
      false,
    );
  });

  it("simulation buttons hidden in production", () => {
    const production = negotiationActions({
      state: "ASK_DRAFTED",
      role: "buyer",
      allowedActions: [],
      firewallOk: true,
      approvalStatus: null,
      simulationEnabled: false,
    });
    expect(
      production.some((spec) => spec.id === "try_fabricated_number"),
    ).toBe(false);

    const local = negotiationActions({
      state: "ASK_DRAFTED",
      role: "buyer",
      allowedActions: [],
      firewallOk: true,
      approvalStatus: null,
      simulationEnabled: true,
    });
    expect(local.some((spec) => spec.id === "try_fabricated_number")).toBe(
      true,
    );

    render(
      <ActionsBar specs={production} role="buyer" onAction={() => undefined} />,
    );
    expect(
      screen.queryByRole("button", { name: /fabricated number/i }),
    ).not.toBeInTheDocument();
  });

  it("SUPPLIER_RESPONSE with failed checks renders the classify form", () => {
    const onClassify = vi.fn();
    render(
      <SupplierReplyPanel
        message={{
          id: "m1",
          body: "We can offer 4.62 per unit, DAP Newark, Net 30",
          claims: [],
          classification: {
            kind: "counter",
            counter_price: "4.620000",
            check_reasons: ["no_reference_quote"],
          },
          direction: "in",
          firewall_result: null,
          in_reply_to: null,
          message_id: null,
          round: 1,
          sent_at: null,
          status: "received",
        }}
        reviewItemId="r1"
        onClassify={onClassify}
      />,
    );
    expect(screen.queryByText(/classification in progress/i)).toBeNull();
    expect(screen.getByRole("list", { name: /failed checks/i })).toHaveTextContent(
      "no_reference_quote",
    );
    const submit = screen.getByRole("button", { name: /classify reply/i });
    expect(submit).toBeDisabled();
    fireEvent.click(screen.getByRole("radio", { name: "Counter" }));
    fireEvent.change(screen.getByLabelText("Counter price"), {
      target: { value: "4.62" },
    });
    fireEvent.click(submit);
    expect(onClassify).toHaveBeenCalledWith({
      action: "classify_reply_manual",
      kind: "counter",
      counter_price: "4.62",
    });
  });
});
