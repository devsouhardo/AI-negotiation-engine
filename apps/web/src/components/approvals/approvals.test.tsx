import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { components } from "@/api/types";

import { DecisionButtons } from "./DecisionButtons";
import { RiskTierTable } from "./RiskTierTable";

type Approval = components["schemas"]["ApprovalOut"];
type Policy = components["schemas"]["NegotiationPolicyRead"];

const approval: Approval = {
  allowed_actions: ["approve", "reject"],
  created_at: "2026-09-05T16:20:00Z",
  decided_at: null,
  decided_by: null,
  decided_by_name: null,
  id: "APR-88",
  policy_result: {},
  reason: "Information request only",
  requested_by: "requester-1",
  requested_by_name: "Priya Buyer",
  risk_tier: "high",
  status: "pending",
  subject_id: "subject-1",
  subject_link: null,
  subject_summary: "Apex Packaging Co, corrugated box, 0.865 USD",
  subject_type: "negotiation_message",
  tenant_id: "tenant-1",
  updated_at: "2026-09-05T16:20:00Z",
  why_this_tier: ["Strategic supplier"],
};

const policy: Policy = {
  allow_contract_changes: false,
  allow_volume_commitments: false,
  auto_send_low_risk: true,
  autonomy_level: 1,
  autonomy_options: [],
  base_currency: "USD",
  created_at: "2026-09-01T00:00:00Z",
  id: "policy-1",
  max_concession_pct: "12",
  medium_requires_approval: true,
  min_supplier_score: 60,
  payment_terms_max_days: 60,
  spend_high_threshold: "25000",
  tenant_id: "tenant-1",
  updated_at: "2026-09-01T00:00:00Z",
};

describe("approvals", () => {
  it("buttons follow allowed_actions with reason titles", () => {
    const onDecision = vi.fn();
    const { rerender } = render(
      <DecisionButtons
        approval={approval}
        allowedActions={[]}
        disabledReason="admin only"
        onDecision={onDecision}
      />,
    );

    expect(screen.getByRole("button", { name: "Approve" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Approve" })).toHaveAttribute(
      "title",
      "admin only",
    );
    expect(screen.getByRole("button", { name: "Reject" })).toBeDisabled();

    rerender(
      <DecisionButtons
        approval={approval}
        allowedActions={["approve", "reject"]}
        onDecision={onDecision}
      />,
    );

    expect(screen.getByRole("button", { name: "Approve" })).toBeEnabled();
    expect(screen.getByRole("button", { name: "Reject" })).toBeEnabled();
    expect(onDecision).not.toHaveBeenCalled();
  });

  it("reject requires a note", () => {
    const onDecision = vi.fn();
    render(
      <DecisionButtons
        approval={approval}
        allowedActions={["reject"]}
        onDecision={onDecision}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: "Reject" }));
    const confirm = screen.getByRole("button", { name: "Confirm reject" });
    expect(confirm).toBeDisabled();

    fireEvent.change(screen.getByLabelText("Rejection note"), {
      target: { value: "Ask for a smaller concession" },
    });
    expect(confirm).toBeEnabled();
    fireEvent.click(confirm);
    expect(onDecision).toHaveBeenCalledWith(
      "reject",
      "Ask for a smaller concession",
    );
  });

  it("tier table reflects policy toggles", () => {
    const { rerender } = render(<RiskTierTable policy={policy} />);

    expect(screen.getByText("Auto-send permitted")).toBeInTheDocument();
    expect(screen.getByText("Buyer or admin")).toBeInTheDocument();

    rerender(
      <RiskTierTable
        policy={{
          ...policy,
          auto_send_low_risk: false,
          medium_requires_approval: false,
        }}
      />,
    );

    expect(screen.getByText("Buyer approval")).toBeInTheDocument();
    expect(screen.getAllByText("Auto-send permitted")).toHaveLength(1);
  });
});
