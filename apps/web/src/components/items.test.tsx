import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { ReactElement } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { components } from "@/api/types";

const mocks = vi.hoisted(() => ({ GET: vi.fn(), POST: vi.fn() }));

vi.mock("@/lib/apiClient", () => ({ apiClient: mocks }));

import { ObservationPrice } from "./items/ItemDetail";
import { PriceChart } from "./items/PriceChart";
import { SameItemSuggestions } from "./items/SameItemSuggestions";
import { PackList } from "./PackList";
import { Sparkline } from "./Sparkline";

type ItemPack = components["schemas"]["ItemPackOut"];
type Observation = components["schemas"]["PriceHistoryObservation"];

const ITEM = "11111111-1111-7111-8111-111111111111";

function pack(overrides: Partial<ItemPack>): ItemPack {
  return {
    canonical_item_id: ITEM,
    confirmed: false,
    confirmed_at: null,
    confirmed_by: null,
    confirmed_by_name: null,
    created_at: "2026-09-01T00:00:00Z",
    id: "22222222-2222-7222-8222-222222222222",
    pack_name: "case",
    tenant_id: "33333333-3333-7333-8333-333333333333",
    units_per_pack: null,
    updated_at: "2026-09-01T00:00:00Z",
    ...overrides,
  };
}

const box = pack({
  id: "box",
  pack_name: "box",
  units_per_pack: "100.000000",
  confirmed: true,
  confirmed_at: "2026-09-30T10:00:00Z",
  confirmed_by: "44444444-4444-7444-8444-444444444444",
  confirmed_by_name: "Lena Fischer",
});
const casePack = pack({ id: "case", units_per_pack: "1000.000000" });

const observation: Observation = {
  confidence: null,
  currency: "USD",
  id: "55555555-5555-7555-8555-555555555555",
  incoterm: "DAP",
  normalization_status: "unresolved",
  normalized_unit_price: null,
  observed_at: "2026-09-05T00:00:00Z",
  pack: null,
  quoted_price: "470.00",
  quoted_unit: "case",
  site: null,
  source_ref: "66666666-6666-7666-8666-666666666666",
  source_type: "quote",
  supplier: { id: "77777777-7777-7777-8777-777777777777", name: "Crestline Distribution" },
  tax_included: false,
  unresolved_reasons: ["pack_unconfirmed", "tax_unknown"],
};

function renderWithQuery(ui: ReactElement): void {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

describe("item controls", () => {
  beforeEach(() => {
    mocks.GET.mockReset();
    mocks.POST.mockReset();
  });

  it("sparkline points scale to min max in the list's 56 by 16 box", () => {
    render(<Sparkline values={[0, 5, 10]} />);

    const line = screen.getByTestId("sparkline").querySelector("polyline");
    expect(line).toHaveAttribute("points", "0,14 28,8 56,2");
  });

  it("a confirmed pack says who confirmed it; an unconfirmed one asks for its size beside Confirm and says what waits", () => {
    const onConfirm = vi.fn();
    render(
      <PackList
        packs={[box, casePack]}
        baseUnit="each"
        timezone="UTC"
        suppliersByPack={new Map([["case", ["Crestline Distribution"]]])}
        confirming={undefined}
        error={null}
        onConfirm={onConfirm}
      />,
    );

    expect(screen.getByText("box = 100 each")).toBeInTheDocument();
    expect(screen.getByText("confirmed")).toHaveAttribute("data-tone", "ok");
    expect(screen.getByText("by Lena Fischer, Sep 30, 2026")).toBeInTheDocument();
    expect(screen.getByText("case = ? each")).toBeInTheDocument();
    expect(screen.getByText("not confirmed")).toHaveAttribute("data-tone", "need");
    expect(screen.getByText("so Crestline Distribution's case prices are not compared")).toBeInTheDocument();

    const units = screen.getByLabelText("Units per pack for case");
    expect(units).toHaveValue("1000");
    fireEvent.change(units, { target: { value: "1,0.5" } });
    fireEvent.click(screen.getByRole("button", { name: "Confirm" }));
    expect(screen.getByText("Units per pack must be a number above 0.")).toBeInTheDocument();
    expect(units).toHaveAttribute("aria-invalid", "true");
    expect(onConfirm).not.toHaveBeenCalled();

    fireEvent.change(units, { target: { value: "1000" } });
    fireEvent.click(screen.getByRole("button", { name: "Confirm" }));
    expect(onConfirm).toHaveBeenCalledWith(casePack, "1000");
  });

  it("a refused confirm sits under its field", () => {
    render(
      <PackList
        packs={[casePack]}
        baseUnit="each"
        timezone="UTC"
        suppliersByPack={new Map()}
        confirming={undefined}
        error={{ packId: "case", message: "Pack size already confirmed" }}
        onConfirm={() => undefined}
      />,
    );

    expect(screen.getByText("Not saved: Pack size already confirmed")).toBeInTheDocument();
    expect(screen.getByText("so case prices are not compared")).toBeInTheDocument();
  });

  it("a price not compared says why in words, never a number or a code", () => {
    render(<ObservationPrice observation={observation} />);

    expect(screen.getByText("not compared")).toHaveAttribute("data-tone", "need");
    expect(
      screen.getByText("The pack size is not confirmed. It is unclear whether the price includes tax."),
    ).toBeInTheDocument();
    expect(document.body).not.toHaveTextContent("pack_unconfirmed");
    expect(screen.queryByText("470.00")).not.toBeInTheDocument();
  });

  it("the chart plots the API's monthly medians against the baseline", () => {
    render(
      <PriceChart
        months={[
          { month: "2026-09-01", median: "0.515000", min: "0.5", count: 2 },
          { month: "2026-10-01", median: "0.505000", min: "0.5", count: 1 },
        ]}
        baseline="0.520000"
        unit="each"
      />,
    );

    const chart = screen.getByRole("img", { name: "Monthly median per each: Sep 0.515, Oct 0.505. Baseline 0.520." });
    const bars = chart.querySelectorAll("rect");
    expect(bars).toHaveLength(2);
    expect(bars[1]).toHaveAttribute("fill", "#fff");
    expect(within(chart).getByText("baseline")).toBeInTheDocument();
    expect(within(chart).getByText("0.520")).toBeInTheDocument();
  });

  it("is this the same item: Same item links the line, Not this drops the suggestion", async () => {
    mocks.GET.mockResolvedValue({
      data: [
        {
          id: "line-1",
          supplier_id: "s1",
          supplier_name: "Northwind Traders",
          supplier_sku: null,
          description: "Nitrile gloves box of 100",
          review_item_id: "review-1",
          candidates: [{ canonical_item_id: ITEM, name: "Nitrile gloves", score: 0.8 }],
        },
        {
          id: "line-2",
          supplier_id: "s2",
          supplier_name: "Lakeshore Retail",
          supplier_sku: null,
          description: "Nitrile gloves box of 100",
          review_item_id: "review-2",
          candidates: [{ canonical_item_id: ITEM, name: "Nitrile gloves", score: 0.8 }],
        },
      ],
    });
    mocks.POST.mockResolvedValue({ data: {} });
    renderWithQuery(<SameItemSuggestions itemId={ITEM} />);

    fireEvent.click(await screen.findByRole("button", { name: "Same item: Nitrile gloves box of 100 from Northwind Traders" }));
    await waitFor(() => {
      expect(mocks.POST).toHaveBeenCalledWith("/review/{item_id}/resolve", {
        params: { path: { item_id: "review-1" } },
        body: { action: "link_item", canonical_item_id: ITEM },
      });
    });
    expect(mocks.GET).toHaveBeenCalledWith("/catalog-items/unmapped", { params: { query: { candidate_item_id: ITEM } } });

    fireEvent.click(screen.getByRole("button", { name: "Not this: Nitrile gloves box of 100 from Lakeshore Retail" }));
    await waitFor(() => {
      expect(mocks.POST).toHaveBeenCalledWith("/catalog-items/{catalog_item_id}/reject-candidate", {
        params: { path: { catalog_item_id: "line-2" } },
        body: { canonical_item_id: ITEM },
      });
    });
  });

  it("is this the same item says nothing when no line looks like the item", async () => {
    mocks.GET.mockResolvedValue({ data: [] });
    renderWithQuery(<SameItemSuggestions itemId={ITEM} />);

    await waitFor(() => {
      expect(mocks.GET).toHaveBeenCalled();
    });
    expect(screen.queryByText("Is this the same item?")).toBeNull();
  });
});
