import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { components } from "@/api/types";
import { ADMIN, approval, message, negotiation } from "@/components/negotiation/testFixtures";
import { withRouter } from "@/test/router";

const mocks = vi.hoisted(() => ({ GET: vi.fn(), POST: vi.fn(), PUT: vi.fn() }));

vi.mock("@/lib/apiClient", () => ({ apiClient: mocks }));
vi.mock("@/lib/auth", () => ({ useRole: () => "admin" }));

import { NegotiationWorkspacePage, Route, targetDistance } from "./negotiations.$id";

type Detail = components["schemas"]["NegotiationDetailOut"];

function serve(detail: Detail): void {
  mocks.GET.mockImplementation((path: string) => {
    switch (path) {
      case "/negotiations/{negotiation_id}":
        return Promise.resolve({ data: detail });
      case "/activity/audit":
        return Promise.resolve({ data: { items: [], total: 0, limit: 50, offset: 0 } });
      case "/me":
        return Promise.resolve({ data: { user_id: ADMIN, role: "admin" } });
      case "/me/permissions":
        return Promise.resolve({ data: { permissions: ["approval.decide.medium", "approval.decide.high"] } });
      case "/suppliers/{supplier_id}":
        return Promise.resolve({ data: { id: "sup-1", contacts: [{ email: "sales@bluepeak.example" }] } });
      case "/settings/display":
        return Promise.resolve({ data: { timezone: "UTC" } });
      default:
        return Promise.resolve({ data: [] });
    }
  });
}

function renderPage(): void {
  vi.spyOn(Route, "useParams").mockReturnValue({ id: "neg-1" });
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  render(
    withRouter(
      <QueryClientProvider client={client}>
        <NegotiationWorkspacePage />
      </QueryClientProvider>,
    ),
  );
}

describe("negotiation workspace", () => {
  beforeEach(() => {
    mocks.GET.mockReset();
    mocks.POST.mockReset();
  });

  it("puts the email, its sources, the checks, the risk in words and the decision in one place", async () => {
    serve(
      negotiation({
        state: "WAITING_APPROVAL",
        target_price: "4.550000",
        risk_tier: "medium",
        messages: [message()],
        approvals: [approval()],
      }),
    );
    mocks.POST.mockResolvedValue({ data: approval({ status: "approved" }) });
    renderPage();

    expect(await screen.findByRole("heading", { name: "Bluepeak Logistics · Stretch film 500mm x 300m 17mu" })).toBeVisible();
    expect(screen.getByText(/medium risk: an ordinary price ask inside your 12% limit, so a buyer or admin can approve/)).toBeVisible();
    expect(screen.getByTestId("state-current")).toHaveTextContent("WAITING_APPROVAL");
    expect(screen.getByTestId("step-approve")).toHaveTextContent("Waiting on you");
    expect(await screen.findByText("sales@bluepeak.example")).toBeVisible();
    expect(screen.getByTestId("draft-subject")).toHaveTextContent("Negotiation ask - ref neg-1");
    // The phone's top bar (#799): back to Home, and the risk as a tag.
    expect(screen.getByRole("link", { name: "‹ Home" })).toHaveAttribute("href", "/");
    expect(screen.getByText("Medium risk")).toBeVisible();
    expect(screen.getByTestId("firewall-table")).toHaveTextContent("your target");
    expect(screen.getByRole("region", { name: "Policy checks" })).toHaveTextContent("all pass");

    const approve = screen.getByRole("button", { name: /^approve$/i });
    expect(approve).toBeEnabled();
    expect(screen.getByRole("button", { name: "Reject with reason" })).toBeEnabled();
    fireEvent.click(approve);
    await waitFor(() => {
      expect(mocks.POST).toHaveBeenCalledWith("/approvals/{approval_id}/approve", {
        params: { path: { approval_id: "apr-1" } },
      });
    });
  });

  it("shows a disabled Approve with the reason when the server says no", async () => {
    serve(
      negotiation({
        state: "WAITING_APPROVAL",
        messages: [message()],
        approvals: [approval({ allowed_actions: [], risk_tier: "high", why_this_tier: ["concession_above_limit"] })],
      }),
    );
    renderPage();
    const approve = await screen.findByRole("button", { name: /^approve$/i });
    expect(approve).toBeDisabled();
    expect(screen.getByTestId("step-approve")).toHaveTextContent("Waiting on an approver");
  });

  it("after approval the buyer opens it in the mail app, then marks it sent", async () => {
    serve(
      negotiation({
        state: "WAITING_APPROVAL",
        messages: [message()],
        approvals: [
          approval({ status: "approved", allowed_actions: [], decided_by: ADMIN, decided_by_name: "Ada Admin", decided_at: "2026-10-11T12:14:00Z" }),
        ],
      }),
    );
    const mailto = "mailto:sales@bluepeak.example?subject=ask&body=hello";
    mocks.POST.mockResolvedValue({ data: { mode: "mailto", mailto } });
    renderPage();

    expect(await screen.findByText(/Approved by Ada Admin at Oct 11, 2026, 12:14 PM/)).toBeVisible();
    expect(screen.getByText(/APRON never sends email/)).toBeVisible();
    expect(screen.getByRole("button", { name: "I sent it" })).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "Open in mail app" }));
    expect(await screen.findByRole("link", { name: "Open in mail app" })).toHaveAttribute("href", mailto);
    await waitFor(() => {
      expect(screen.getByRole("button", { name: "I sent it" })).toBeEnabled();
    });
  });

  it("Edit target reopens the target step from the approval bar, filled with the current prices", async () => {
    serve(
      negotiation({
        state: "WAITING_APPROVAL",
        target_price: "4.550000",
        walk_away_price: "4.700000",
        messages: [message()],
        approvals: [approval()],
      }),
    );
    mocks.POST.mockResolvedValue({ data: negotiation({ state: "TARGET_SET" }) });
    renderPage();

    fireEvent.click(await screen.findByRole("button", { name: "Edit target" }));
    const target = screen.getByLabelText("Target price");
    expect(target).toHaveValue("4.550");
    expect(screen.getByLabelText("Walk-away price")).toHaveValue("4.700");
    fireEvent.change(target, { target: { value: "4.50" } });
    fireEvent.click(screen.getByRole("button", { name: "Save target" }));
    await waitFor(() => {
      expect(mocks.POST).toHaveBeenCalledWith("/negotiations/{negotiation_id}/target", {
        params: { path: { negotiation_id: "neg-1" } },
        body: { target_price: "4.50", walk_away_price: "4.700" },
      });
    });
  });

  it("states a counter against the target from the API and accepts it through an approval", async () => {
    const reply = message({
      id: "msg-in-1",
      direction: "in",
      status: "received",
      body: "We can do 4.62 for Q4, delivery unchanged.",
      classification: { kind: "counter", counter_price: "4.620000", quoted_span: "We can do 4.62 for Q4" },
    });
    serve(
      negotiation({
        state: "COUNTER",
        target_price: "4.550000",
        messages: [message(), reply],
        counter: {
          message_id: "msg-in-1",
          price: "4.620000",
          pct_from_target: "1.5",
          accept_needs_approval: true,
          agreed_from_default: "2026-11-01",
        },
      }),
    );
    mocks.POST.mockResolvedValue({ data: {} });
    renderPage();

    expect(await screen.findByText("a counter at 4.620/unit")).toBeVisible();
    expect(screen.getByText(/1\.5% above your target/)).toBeVisible();
    expect(screen.getByLabelText("Agreed from")).toHaveValue("2026-11-01");
    fireEvent.click(screen.getByRole("button", { name: "Accept 4.620, needs approval" }));
    await waitFor(() => {
      expect(mocks.POST).toHaveBeenCalledWith("/negotiations/{negotiation_id}/accept-counter", {
        params: { path: { negotiation_id: "neg-1" } },
        body: { agreed_from: "2026-11-01" },
      });
    });

    fireEvent.click(screen.getByRole("button", { name: "Not a counter?" }));
    expect(screen.queryByRole("radio", { name: "Other" })).toBeNull();
    fireEvent.click(screen.getByRole("radio", { name: "Accept" }));
    fireEvent.click(screen.getByRole("button", { name: "Classify reply" }));
    await waitFor(() => {
      expect(mocks.POST).toHaveBeenCalledWith("/negotiations/{negotiation_id}/reclassify", {
        params: { path: { negotiation_id: "neg-1" } },
        body: { kind: "accept", counter_price: null },
      });
    });
  });

  it("a pending accept waits on its approver; an agreed one names its start date", async () => {
    const reply = message({
      id: "msg-in-1",
      direction: "in",
      status: "received",
      classification: { kind: "counter", counter_price: "4.620000" },
    });
    serve(
      negotiation({
        state: "COUNTER",
        target_price: "4.550000",
        messages: [reply],
        approvals: [approval({ id: "apr-accept", subject_id: "msg-in-1", action: "accept_counter", agreed_from: "2026-11-01" })],
        counter: {
          message_id: "msg-in-1",
          price: "4.620000",
          pct_from_target: "1.5",
          accept_needs_approval: true,
          agreed_from_default: "2026-10-13",
        },
      }),
    );
    renderPage();

    expect(await screen.findByText(/Accept 4\.620\/unit from Nov 1, 2026 waits on you\./)).toBeVisible();
    expect(screen.getByLabelText("Agreed from")).toHaveValue("2026-11-01");
    expect(screen.getByRole("button", { name: "Change start date" })).toBeEnabled();
    expect(screen.getByRole("button", { name: /^approve$/i })).toBeEnabled();
  });

  it("an approved accept reads as agreed from its date", async () => {
    serve(
      negotiation({
        state: "ACCEPT",
        target_price: "4.620000",
        agreed_from: "2026-11-01",
        messages: [
          message({
            id: "msg-in-1",
            direction: "in",
            status: "received",
            classification: { kind: "counter", counter_price: "4.620000", written_confirmation: true },
          }),
        ],
      }),
    );
    renderPage();
    expect(await screen.findByText("Agreed 4.620/unit from Nov 1, 2026")).toBeVisible();
  });

  it("reads the API's signed percent as above, below or at the target", () => {
    expect(targetDistance("1.5")).toBe("1.5% above your target");
    expect(targetDistance("-1.1")).toBe("1.1% below your target");
    expect(targetDistance("0.0")).toBe("at your target");
  });

  it("closed lost says so in words", async () => {
    serve(
      negotiation({ state: "CLOSED", closed_outcome: "lost", closed_at: "2026-10-11T15:00:00Z", target_price: "4.550000" }),
    );
    renderPage();
    expect(await screen.findByText(/^Closed lost on Oct 11, 2026, 3:00 PM/)).toBeVisible();
    expect(screen.getByTestId("step-close")).toHaveTextContent("Lost");
  });
});
