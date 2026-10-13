import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { components } from "@/api/types";
import { ADMIN, approval as pendingApproval, message, negotiation } from "@/components/negotiation/testFixtures";
import { withRouter } from "@/test/router";

const mocks = vi.hoisted(() => ({ GET: vi.fn(), POST: vi.fn() }));

vi.mock("@/lib/apiClient", () => ({ apiClient: mocks }));

import { ApprovalsTable } from "./ApprovalsTable";
import { DecisionButtons } from "./DecisionButtons";
import { RiskTierTable } from "./RiskTierTable";

type Approval = components["schemas"]["ApprovalOut"];
type Policy = components["schemas"]["NegotiationPolicyRead"];

const approval: Approval = {
  action: "send_ask",
  agreed_from: null,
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
    expect(screen.getByRole("button", { name: "Reject with reason" })).toBeDisabled();

    rerender(
      <DecisionButtons
        approval={approval}
        allowedActions={["approve", "reject"]}
        onDecision={onDecision}
      />,
    );

    expect(screen.getByRole("button", { name: "Approve" })).toBeEnabled();
    expect(screen.getByRole("button", { name: "Reject with reason" })).toBeEnabled();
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

    fireEvent.click(screen.getByRole("button", { name: "Reject with reason" }));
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

  it("shows each pending approval as the decision card and decided ones as a line", async () => {
    const decided = pendingApproval({
      id: "apr-0",
      status: "approved",
      allowed_actions: [],
      decided_by: ADMIN,
      decided_by_name: "Ada Admin",
      subject_summary: "Meridian Supplies, Nitrile gloves, 0.455 USD",
    });
    mocks.GET.mockImplementation((path: string) => {
      switch (path) {
        case "/approvals":
          return Promise.resolve({ data: [decided, pendingApproval()] });
        case "/negotiations/{negotiation_id}":
          return Promise.resolve({
            data: negotiation({ state: "WAITING_APPROVAL", messages: [message()] }),
          });
        case "/suppliers/{supplier_id}":
          return Promise.resolve({ data: { id: "sup-1", contacts: [{ email: "sales@bluepeak.example" }] } });
        case "/me":
          return Promise.resolve({ data: { user_id: ADMIN, role: "admin" } });
        case "/me/permissions":
          return Promise.resolve({ data: { permissions: ["approval.decide.medium"] } });
        default:
          return Promise.resolve({ data: { timezone: "UTC" } });
      }
    });
    render(
      withRouter(
        <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
          <ApprovalsTable policy={policy} />
        </QueryClientProvider>,
      ),
    );

    const card = await screen.findByTestId("approval-row-apr-1");
    // The subject opens the screen the API resolved for it.
    expect(within(card).getByRole("link", { name: /^Bluepeak Logistics/ })).toHaveAttribute(
      "href",
      "/negotiations/neg-1",
    );
    expect(card).toHaveTextContent(
      "medium risk: an ordinary price ask inside your 12% limit, so a buyer or admin can approve",
    );
    expect(await within(card).findByTestId("draft-body")).toHaveTextContent("We are requesting 4.55/unit");
    expect(within(card).getByTestId("firewall-table")).toHaveTextContent("your target");
    expect(within(card).getByRole("region", { name: "Policy checks" })).toHaveTextContent("all pass");
    expect(within(card).getByRole("button", { name: "Approve" })).toBeEnabled();

    const line = screen.getByTestId("approval-row-apr-0");
    expect(line).toHaveTextContent("Approved by Ada Admin");
    expect(within(line).queryByRole("button")).toBeNull();
  });

  it("an accept of a supplier's counter shows the reply and the price it agrees, not a draft", async () => {
    const accept = pendingApproval({
      id: "apr-accept",
      subject_id: "msg-in-1",
      action: "accept_counter",
      agreed_from: "2026-11-01",
      subject_summary: "Accept Bluepeak Logistics's counter, Stretch film 500mm x 300m 17mu, 4.620 USD",
    });
    const reply = message({
      id: "msg-in-1",
      direction: "in",
      status: "received",
      body: "We can do 4.62 for Q4, delivery unchanged.",
      classification: { kind: "counter", counter_price: "4.620000" },
    });
    mocks.GET.mockImplementation((path: string) => {
      switch (path) {
        case "/approvals":
          return Promise.resolve({ data: [accept] });
        case "/negotiations/{negotiation_id}":
          return Promise.resolve({
            data: negotiation({
              state: "COUNTER",
              messages: [message(), reply],
              counter: {
                message_id: "msg-in-1",
                price: "4.620000",
                pct_from_target: "1.5",
                accept_needs_approval: true,
                agreed_from_default: "2026-10-13",
              },
            }),
          });
        case "/me":
          return Promise.resolve({ data: { user_id: ADMIN, role: "admin" } });
        case "/me/permissions":
          return Promise.resolve({ data: { permissions: ["approval.decide.medium"] } });
        default:
          return Promise.resolve({ data: { timezone: "UTC" } });
      }
    });
    render(
      withRouter(
        <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
          <ApprovalsTable policy={policy} />
        </QueryClientProvider>,
      ),
    );

    const card = await screen.findByTestId("approval-row-apr-accept");
    expect(await within(card).findByText(/Approving agrees 4\.620\/unit from Nov 1, 2026\./)).toBeVisible();
    expect(card).toHaveTextContent("We can do 4.62 for Q4, delivery unchanged.");
    expect(within(card).queryByTestId("draft-body")).toBeNull();
    expect(within(card).getByRole("button", { name: "Approve" })).toBeEnabled();
  });
});
