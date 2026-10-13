import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { components } from "@/api/types";
import { ADMIN, approval, message, negotiation } from "@/components/negotiation/testFixtures";
import { withRouter } from "@/test/router";

const mocks = vi.hoisted(() => ({ GET: vi.fn(), POST: vi.fn(), PUT: vi.fn() }));

vi.mock("@/lib/apiClient", () => ({ apiClient: mocks }));
vi.mock("@/lib/auth", () => ({ useRole: () => "admin" }));

import { NegotiationWorkspacePage, Route } from "./negotiations.$id";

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

  it("closed lost says so in words", async () => {
    serve(
      negotiation({ state: "CLOSED", closed_outcome: "lost", closed_at: "2026-10-11T15:00:00Z", target_price: "4.550000" }),
    );
    renderPage();
    expect(await screen.findByText(/^Closed lost on Oct 11, 2026, 3:00 PM/)).toBeVisible();
    expect(screen.getByTestId("step-close")).toHaveTextContent("Lost");
  });
});
