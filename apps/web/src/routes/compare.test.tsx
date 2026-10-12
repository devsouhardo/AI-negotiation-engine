import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { testRouter, withRouter } from "@/test/router";

const mocks = vi.hoisted(() => ({ GET: vi.fn(), POST: vi.fn() }));

vi.mock("@/lib/apiClient", () => ({ apiClient: mocks }));

import { ComparePage, Route } from "./compare";

const ITEM = "036a7260-92d2-5cd8-bb75-1ec40c4ac76e";
const DRUM = "aaaaaaaa-aaaa-7aaa-8aaa-aaaaaaaaaaaa";
const CASE = "bbbbbbbb-bbbb-7bbb-8bbb-bbbbbbbbbbbb";
const MERIDIAN = "eeeeeeee-eeee-7eee-8eee-eeeeeeeeeeee";
const OPPORTUNITY = "ffffffff-ffff-7fff-8fff-ffffffffffff";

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

const meridianRow = {
  supplier: { id: MERIDIAN, name: "Meridian Supplies" },
  quote_reference: "SQ-2031-B",
  raw: {
    quoted_price: "2.90",
    quoted_unit: "L",
    currency: "USD",
    pack_name: null,
    pack_qty_claimed: null,
    tax_included: false,
    tax_rate: "0",
    incoterm: "DAP",
    freight_amount: "0",
    min_quantity: null,
    payment_terms: null,
  },
  naive_number: "2.90",
  naive_saving: "20",
  normalized: {
    unit_price_ex_tax: "2.900000",
    freight_per_unit: "0",
    discount_per_unit: null,
    landed_unit_price: "2.900000",
    currency: "USD",
    fx_rate: "1",
    fx_rate_date: "2026-09-15",
  },
  blocked_reasons: [],
  confidence: "verified",
  assumptions: [],
  delta_pct: "-6.5",
  status: "comparable",
};

const withBest = {
  ...comparison,
  rows: [meridianRow],
  best: meridianRow,
  best_reason: null,
  savings_per_year: "20.00",
};

function opportunity(overrides: Record<string, unknown> = {}) {
  return {
    id: OPPORTUNITY,
    kind: "cheaper_quote",
    status: "open",
    confidence: "verified",
    title: "Hand sanitizer: Meridian below Apex",
    supplier: { id: MERIDIAN, name: "Meridian Supplies" },
    item: { id: ITEM, name: "Hand sanitizer 5L" },
    can_negotiate: true,
    negotiate_block_reason: null,
    ...overrides,
  };
}

function serve(routes: Record<string, unknown>): void {
  mocks.GET.mockImplementation((path: string) => {
    if (path in routes) return Promise.resolve({ data: routes[path] });
    if (path === "/review") return Promise.resolve({ data: [] });
    throw new Error(`Unexpected GET ${path}`);
  });
}

function renderPage(router = testRouter()): void {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  render(
    withRouter(
      <QueryClientProvider client={queryClient}>
        <ComparePage />
      </QueryClientProvider>,
      router,
    ),
  );
}

describe("compare route", () => {
  beforeEach(() => {
    mocks.GET.mockReset();
    mocks.POST.mockReset();
    vi.spyOn(Route, "useSearch").mockReturnValue({ itemId: ITEM });
    serve({ "/items/{item_id}": sanitizer, "/compare": comparison });
  });

  it("renders the item's own packs and base unit, never the gloves chain", async () => {
    renderPage();

    expect(
      await screen.findByLabelText("ItemPack: 1 case = 20 L (confirm)"),
    ).toBeInTheDocument();
    expect(
      screen.getByLabelText("ItemPack: 1 drum = 5 L (confirm)"),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("heading", { name: "Hand sanitizer 5L" }),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Baseline 3.100 /L from Apex invoice INV-1"),
    ).toBeInTheDocument();
    expect(screen.getByText("you buy 100 L a year")).toBeInTheDocument();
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
    serve({
      "/items/{item_id}": { ...sanitizer, packs: [pack(CASE, "stack", null)] },
      "/compare": comparison,
    });
    renderPage();

    expect(
      await screen.findByText("1 stack = size not stated"),
    ).toBeInTheDocument();
    expect(screen.queryByRole("checkbox", { name: /stack/ })).toBeNull();
  });

  it("leads with the best switch and its yearly saving from the API", async () => {
    serve({
      "/items/{item_id}": sanitizer,
      "/compare": withBest,
      "/opportunities": { items: [opportunity()] },
    });
    renderPage();

    const hero = await screen.findByTestId("compare-hero");
    expect(hero).toHaveTextContent(
      "Meridian Supplies at 2.900/L landed, 6.5% below baseline",
    );
    expect(screen.getByTestId("hero-saving")).toHaveTextContent(/^20\.00$/);
    expect(hero).toHaveTextContent(
      "USD/yr · verified · no model produced this number",
    );

    const why = screen.getByRole("button", { name: "Why this number" });
    const panel = document.getElementById(
      why.getAttribute("aria-controls") ?? "",
    );
    expect(panel).not.toBeVisible();
    fireEvent.click(why);
    expect(why).toHaveAttribute("aria-expanded", "true");
    expect(panel).toBeVisible();
    expect(panel).toHaveTextContent(
      "(3.100 baseline - 2.900 landed) x 100 L a year = 20.00 USD a year",
    );
  });

  it("Start negotiation starts the matching opportunity and opens it in place", async () => {
    serve({
      "/items/{item_id}": sanitizer,
      "/compare": withBest,
      "/opportunities": { items: [opportunity()] },
    });
    mocks.POST.mockResolvedValue({ data: { id: "neg-9" } });
    const router = testRouter();
    renderPage(router);

    const start = await screen.findByRole("button", {
      name: "Start negotiation",
    });
    await waitFor(() => {
      expect(start).toBeEnabled();
    });
    fireEvent.click(start);

    await waitFor(() => {
      expect(mocks.POST).toHaveBeenCalledWith(
        "/opportunities/{opportunity_id}/negotiate",
        { params: { path: { opportunity_id: OPPORTUNITY } } },
      );
    });
    await waitFor(() => {
      expect(router.state.location.pathname).toBe("/negotiations/neg-9");
    });
  });

  it("says why Start negotiation is unavailable when no opportunity exists yet", async () => {
    serve({
      "/items/{item_id}": sanitizer,
      "/compare": withBest,
      "/opportunities": {
        items: [opportunity({ item: { id: "other", name: "Other" } })],
      },
    });
    renderPage();

    expect(
      await screen.findByText(
        "APRON has not opened an opportunity for this switch yet.",
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Start negotiation" }),
    ).toBeDisabled();
  });

  it("with no search shows a picker of open RFQs and items with quote counts", async () => {
    vi.spyOn(Route, "useSearch").mockReturnValue({});
    const RFQ = "cccccccc-cccc-7ccc-8ccc-cccccccccccc";
    const OTHER = "dddddddd-dddd-7ddd-8ddd-dddddddddddd";
    serve({
      "/rfqs": {
        items: [
          { id: RFQ, title: "RFQ-2031 Nitrile gloves", status: "sent" },
          { id: OTHER, title: "RFQ-1999 Old towels", status: "closed" },
        ],
      },
      "/quotes": {
        items: [
          {
            rfq_id: RFQ,
            status: "extracted",
            lines: [
              { canonical_item_id: ITEM },
              { canonical_item_id: ITEM },
              { canonical_item_id: null },
            ],
          },
          {
            rfq_id: null,
            status: "superseded",
            lines: [{ canonical_item_id: OTHER }],
          },
        ],
      },
      "/items": {
        items: [sanitizer, { ...sanitizer, id: OTHER, name: "Paper towels" }],
      },
    });
    renderPage();

    const rfq = await screen.findByRole("link", {
      name: "RFQ-2031 Nitrile gloves",
    });
    expect(rfq).toHaveAttribute("href", `/compare?rfqId=${RFQ}`);
    expect(rfq.closest("li")).toHaveTextContent("1 quote · sent");
    const item = screen.getByRole("link", { name: "Hand sanitizer 5L" });
    expect(item).toHaveAttribute("href", `/compare?itemId=${ITEM}`);
    expect(item.closest("li")).toHaveTextContent("1 quote");
    // Breadcrumb (2) plus one RFQ and one item; the closed RFQ and superseded-only item are gone.
    expect(screen.getAllByRole("link")).toHaveLength(4);
  });

  it("the picker says what fills it when there is nothing to compare", async () => {
    vi.spyOn(Route, "useSearch").mockReturnValue({});
    mocks.GET.mockResolvedValue({ data: { items: [] } });
    renderPage();

    expect(
      await screen.findByText("Nothing to compare yet"),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "Bring in quotes" }),
    ).toHaveAttribute("href", "/documents/upload");
  });
});
