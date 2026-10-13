import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { testRouter, withRouter } from "@/test/router";

const mocks = vi.hoisted(() => ({ GET: vi.fn(), POST: vi.fn() }));

vi.mock("@/lib/apiClient", () => ({ apiClient: mocks }));

import { OpportunitiesPage, Route } from "./opportunities.index";

const LOST = "01a0d208-c9c9-70d0-9c73-a8d46084e849";
const MISSING = "00000000-0000-4000-8000-000000000000";
const NOW = "2026-09-05T08:16:00Z";

const lostOpportunity = {
  id: LOST,
  kind: "cheaper_quote",
  status: "lost",
  confidence: "verified",
  title: "Nitrile gloves M: Meridian quote below Apex baseline",
  supplier: { id: "s", name: "Meridian Supplies" },
  item: { id: "i", name: "Nitrile gloves, medium" },
  identified_savings: "3840.00",
  currency: "USD",
  annual_volume: "120000",
  can_negotiate: false,
  negotiate_block_reason: null,
  dismiss_reason: null,
  last_scanned_at: NOW,
  created_at: NOW,
  updated_at: NOW,
  baseline_observation_id: null,
  alternative_type: null,
  alternative_id: null,
  evidence_chain: [],
};

function renderPage(router = testRouter("/opportunities")): void {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  render(
    withRouter(
      <QueryClientProvider client={queryClient}>
        <OpportunitiesPage />
      </QueryClientProvider>,
      router,
    ),
  );
}

describe("opportunities route deep link", () => {
  beforeEach(() => {
    mocks.GET.mockReset();
    mocks.POST.mockReset();
  });

  it("renders a closed opportunity's detail although the default open filter hides it", async () => {
    vi.spyOn(Route, "useSearch").mockReturnValue({ id: LOST });
    mocks.GET.mockImplementation((path: string) => {
      if (path === "/opportunities")
        return Promise.resolve({ data: { items: [] } });
      if (path === "/opportunities/{opportunity_id}")
        return Promise.resolve({ data: lostOpportunity });
      throw new Error(`Unexpected GET ${path}`);
    });
    renderPage();

    expect(
      await screen.findByText(lostOpportunity.title, { exact: false }),
    ).toBeInTheDocument();
  });

  it("shows the idle hint, not a loading state, while nothing is selected", async () => {
    vi.spyOn(Route, "useSearch").mockReturnValue({});
    mocks.GET.mockImplementation((path: string) => {
      if (path === "/opportunities")
        return Promise.resolve({ data: { items: [lostOpportunity] } });
      throw new Error(`Unexpected GET ${path}`);
    });
    const router = testRouter("/opportunities");
    renderPage(router);

    const title = await screen.findByText(lostOpportunity.title, {
      exact: false,
    });
    expect(
      screen.queryByRole("status", { name: "Loading opportunity" }),
    ).not.toBeInTheDocument();
    expect(
      screen.getByText(
        "Select an opportunity to see why APRON trusts the number.",
      ),
    ).toBeInTheDocument();

    // Selecting a row moves the search in place, without reloading the app.
    fireEvent.click(title);
    await waitFor(() => {
      expect(router.state.location.href).toBe(`/opportunities?id=${LOST}`);
    });
  });

  it("renders the not-found alert for a missing id with no open opportunities", async () => {
    vi.spyOn(Route, "useSearch").mockReturnValue({ id: MISSING });
    mocks.GET.mockImplementation((path: string) => {
      if (path === "/opportunities")
        return Promise.resolve({ data: { items: [] } });
      if (path === "/opportunities/{opportunity_id}")
        return Promise.reject(new Error("Not found"));
      throw new Error(`Unexpected GET ${path}`);
    });
    renderPage();

    expect(await screen.findByRole("alert")).toHaveTextContent("Not found");
  });
});
