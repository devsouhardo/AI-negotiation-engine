import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => ({ GET: vi.fn(), POST: vi.fn() }));

vi.mock("@/lib/apiClient", () => ({ apiClient: mocks }));

import { ComparePage, Route } from "./compare";

const ITEM = "036a7260-92d2-5cd8-bb75-1ec40c4ac76e";
const DRUM = "aaaaaaaa-aaaa-7aaa-8aaa-aaaaaaaaaaaa";
const CASE = "bbbbbbbb-bbbb-7bbb-8bbb-bbbbbbbbbbbb";

function pack(id: string, name: string, units: string | null) {
  return {
    id,
    canonical_item_id: ITEM,
    pack_name: name,
    units_per_pack: units,
    confirmed: false,
    confirmed_at: null,
    confirmed_by: null,
  };
}

const sanitizer = {
  id: ITEM,
  name: "Hand sanitizer 5L",
  base_unit: "L",
  packs: [pack(DRUM, "drum", "5.000000"), pack(CASE, "case", "20.000000")],
};

const comparison = {
  baseline: {
    observation_id: "99999999-9999-7999-8999-999999999999",
    price: "3.100000",
    currency: "USD",
    source_type: "invoice",
    source_reference: "INV-1",
    supplier: { id: "s", name: "Apex" },
    observed_at: "2026-07-14",
    quantity: null,
  },
  baseline_reason: null,
  rows: [],
  best: null,
  best_reason: "no_comparable_quote",
  inputs: [],
  annual_volume: "100",
  currency: "USD",
  savings_per_year: null,
};

function renderPage(): void {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  render(
    <QueryClientProvider client={queryClient}>
      <ComparePage />
    </QueryClientProvider>,
  );
}

describe("compare route", () => {
  beforeEach(() => {
    mocks.GET.mockReset();
    mocks.POST.mockReset();
    vi.spyOn(Route, "useSearch").mockReturnValue({ itemId: ITEM });
    mocks.GET.mockImplementation((path: string) => {
      if (path === "/items/{item_id}")
        return Promise.resolve({ data: sanitizer });
      if (path === "/compare") return Promise.resolve({ data: comparison });
      throw new Error(`Unexpected GET ${path}`);
    });
  });

  it("renders the item's own packs and base unit, never the gloves chain", async () => {
    renderPage();

    expect(
      await screen.findByLabelText("ItemPack: 1 case = 20 L (confirm)"),
    ).toBeInTheDocument();
    expect(
      screen.getByLabelText("ItemPack: 1 drum = 5 L (confirm)"),
    ).toBeInTheDocument();
    expect(screen.getByText(/Baseline 3\.100000 \/L/)).toBeInTheDocument();
    expect(screen.getByLabelText(/Normalized view \(per L,/)).toBeChecked();
    expect(screen.queryByText(/each/)).not.toBeInTheDocument();
  });

  it("confirms exactly the pack whose label was ticked", async () => {
    mocks.POST.mockResolvedValue({ data: { ...sanitizer.packs[1] } });
    renderPage();

    fireEvent.click(
      await screen.findByLabelText("ItemPack: 1 case = 20 L (confirm)"),
    );

    await waitFor(() => {
      expect(mocks.POST).toHaveBeenCalledWith("/packs/{pack_id}/confirm", {
        params: { path: { pack_id: CASE } },
      });
    });
    expect(mocks.POST).toHaveBeenCalledTimes(1);
  });

  it("shows an unresolved pack without a confirm box", async () => {
    mocks.GET.mockImplementation((path: string) => {
      if (path === "/items/{item_id}")
        return Promise.resolve({
          data: { ...sanitizer, packs: [pack(CASE, "stack", null)] },
        });
      if (path === "/compare") return Promise.resolve({ data: comparison });
      throw new Error(`Unexpected GET ${path}`);
    });
    renderPage();

    expect(
      await screen.findByText("ItemPack: 1 stack = units not stated"),
    ).toBeInTheDocument();
    expect(screen.queryByRole("checkbox", { name: /stack/ })).toBeNull();
  });
});
