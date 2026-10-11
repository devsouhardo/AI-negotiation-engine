import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { approval, negotiation } from "@/components/negotiation/testFixtures";

const mocks = vi.hoisted(() => ({ GET: vi.fn() }));

vi.mock("@/lib/apiClient", () => ({ apiClient: mocks }));

import { NegotiationsPage } from "./negotiations.index";

function renderPage(): void {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <NegotiationsPage />
    </QueryClientProvider>,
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
    renderPage();

    const first = await screen.findByTestId("negotiation-row-neg-1");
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
