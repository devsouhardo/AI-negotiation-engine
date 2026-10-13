import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { approval, negotiation } from "@/components/negotiation/testFixtures";
import { testRouter, withRouter } from "@/test/router";

const mocks = vi.hoisted(() => ({ GET: vi.fn() }));

vi.mock("@/lib/apiClient", () => ({ apiClient: mocks }));

import { NegotiationsPage } from "./negotiations.index";

function renderPage(router = testRouter()): void {
  render(
    withRouter(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <NegotiationsPage />
      </QueryClientProvider>,
      router,
    ),
  );
}

describe("negotiations list", () => {
  beforeEach(() => {
    mocks.GET.mockReset();
  });

  it("shows each negotiation's six steps and a plain sentence for where it stands", async () => {
    const waiting = negotiation({ id: "neg-1", state: "WAITING_APPROVAL" });
    const approved = negotiation({ id: "neg-2", state: "WAITING_APPROVAL", supplier_name: "Meridian Supplies" });
    mocks.GET.mockImplementation((path: string) =>
      Promise.resolve({
        data: path === "/negotiations" ? { items: [waiting, approved] } : [approval()],
      }),
    );
    const router = testRouter();
    renderPage(router);

    const first = await screen.findByTestId("negotiation-row-neg-1");
    // A row opens its negotiation in place, not by reloading the app.
    fireEvent.click(within(first).getByRole("img", { name: "Step 3 of 6" }));
    await waitFor(() => {
      expect(router.state.location.pathname).toBe("/negotiations/neg-1");
    });
    expect(within(first).getByRole("img", { name: "Step 3 of 6" })).toBeInTheDocument();
    expect(first).toHaveTextContent("Waiting for an approver");
    // No pending approval links to neg-2, so it is approved and waiting to be sent.
    expect(await within(screen.getByTestId("negotiation-row-neg-2")).findByText("Approved, send it from your mail app")).toBeVisible();
    expect(first).not.toHaveTextContent("WAITING_APPROVAL");
  });

  it("says how to start one when there are none", async () => {
    mocks.GET.mockImplementation((path: string) =>
      Promise.resolve({ data: path === "/negotiations" ? { items: [] } : [] }),
    );
    renderPage();
    expect(await screen.findByText("No negotiations yet.")).toBeVisible();
    expect(screen.getByRole("link", { name: "Find a saving to negotiate" })).toHaveAttribute("href", "/opportunities");
  });
});
