import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  createMemoryHistory,
  createRootRoute,
  createRoute,
  createRouter,
  Outlet,
  RouterProvider,
} from "@tanstack/react-router";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "@/api/client";

const mocks = vi.hoisted(() => ({ GET: vi.fn(), POST: vi.fn(), PUT: vi.fn() }));

vi.mock("@/lib/apiClient", () => ({ apiClient: mocks }));

import { ItemsPage } from "@/components/items/ItemsPage";

const GLOVES = "01a0d208-c9c9-70d0-9c73-a8d46084e101";
const NAPKINS = "01a0d208-c9c9-70d0-9c73-a8d46084e102";
const PALLET = "01a0d208-c9c9-70d0-9c73-a8d46084e103";

function packOf(item: string, name: string, units: string | null, confirmed: boolean): object {
  return {
    id: `${item}-${name}`,
    tenant_id: "t",
    canonical_item_id: item,
    pack_name: name,
    units_per_pack: units,
    confirmed,
    confirmed_by: null,
    confirmed_at: null,
    confirmed_by_name: null,
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z",
  };
}

function item(id: string, name: string, extra: object): object {
  return {
    id,
    tenant_id: "t",
    name,
    base_unit: "each",
    category: null,
    declared_annual_volume: null,
    packs: [],
    baseline: null,
    baseline_reason: "no_normalized_observation",
    supplier_count: 0,
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z",
    ...extra,
  };
}

const gloves = item(GLOVES, "Nitrile gloves", {
  category: "Gloves",
  declared_annual_volume: "12000.000000",
  packs: [packOf(GLOVES, "box", "100.000000", true), packOf(GLOVES, "case", "1000.000000", false)],
  baseline: {
    price: "0.120000",
    currency: "USD",
    source: "invoice",
    source_reference: "INV-8812",
    observed_at: "2026-09-01",
    supplier_id: "s",
    supplier_name: "Gloves Co",
  },
  baseline_reason: null,
  supplier_count: 3,
});
const napkins = item(NAPKINS, "Napkins", { baseline_reason: "outside_window" });
const pallet = item(PALLET, "Wooden pallet", { packs: [packOf(PALLET, "stack", null, false)], supplier_count: 2 });

type Serve = {
  items?: object[];
  failItems?: boolean;
  history?: object;
  item?: object | Error;
};

function serve({ items = [gloves, napkins, pallet], failItems = false, history, item: detail }: Serve): void {
  mocks.GET.mockImplementation((path: string, options?: { params?: { query?: { q?: string; candidate_item_id?: string } } }) => {
    const query = options?.params?.query;
    if (path === "/items") {
      if (failItems) return Promise.reject(new Error("offline"));
      const q = query?.q;
      const rows = q === undefined ? items : items.filter((row) => JSON.stringify(row).toLowerCase().includes(q));
      return Promise.resolve({ data: { items: rows, total: rows.length, limit: 200, offset: 0 } });
    }
    if (path === "/catalog-items/unmapped") {
      if (query?.candidate_item_id !== undefined) return Promise.resolve({ data: [] });
      return Promise.resolve({
        data: [
          { id: "l1", review_item_id: "r1", candidates: [] },
          { id: "l2", review_item_id: "r2", candidates: [] },
          { id: "l3", review_item_id: null, candidates: [] },
        ],
      });
    }
    if (path === "/items/{item_id}/price-history")
      return Promise.resolve({ data: history ?? { observations: [], monthly: [], total: 0, limit: 100, offset: 0 } });
    if (path === "/items/{item_id}") {
      if (detail instanceof Error) return Promise.reject(detail);
      return Promise.resolve({ data: detail ?? gloves });
    }
    if (path === "/compare")
      return Promise.resolve({
        data: {
          baseline: null,
          baseline_reason: null,
          rows: [{ status: "comparable" }, { status: "blocked" }],
          best: {
            supplier: { id: "m", name: "Meridian Supplies" },
            quote_reference: "Q-1",
            normalized: { landed_unit_price: "0.110000" },
          },
          best_reason: null,
          inputs: [],
          annual_volume: "0",
          currency: "USD",
          savings_per_year: null,
        },
      });
    if (path === "/settings/display") return Promise.resolve({ data: { timezone: "UTC" } });
    return Promise.reject(new Error(`unexpected ${path}`));
  });
}

function renderAt(path: string) {
  const root = createRootRoute({ component: () => <Outlet /> });
  const stub = (to: string) => createRoute({ getParentRoute: () => root, path: to, component: () => <p>{to}</p> });
  const router = createRouter({
    routeTree: root.addChildren([
      createRoute({ getParentRoute: () => root, path: "/items", component: ItemsPage }),
      createRoute({ getParentRoute: () => root, path: "/items/$id", component: ItemsPage }),
      stub("/review"),
      stub("/documents"),
      stub("/documents/upload"),
    ]),
    history: createMemoryHistory({ initialEntries: [path] }),
  });
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router as never} />
    </QueryClientProvider>,
  );
  return { router, queryClient };
}

/** A list row: a link whose text starts with the item's name. */
function row(name: string): HTMLElement {
  return screen.getByRole("link", { name: new RegExp(`^${name}`) });
}

describe("Items", () => {
  beforeEach(() => {
    mocks.GET.mockReset();
    mocks.POST.mockReset();
    mocks.PUT.mockReset();
  });

  it("on the first day offers the item list import and documents", async () => {
    serve({ items: [] });
    renderAt("/items");

    expect(await screen.findByText("No items yet.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Import item list" })).toHaveAttribute("href", "/documents/upload");
    expect(screen.getByRole("link", { name: "Add documents" })).toHaveAttribute("href", "/documents");
  });

  it("lists each item's baseline, packs and suppliers, filters them, and sends unmatched lines to Check", async () => {
    serve({});
    renderAt("/items");

    await screen.findByText("Nitrile gloves");
    const glovesRow = within(row("Nitrile gloves"));
    expect(glovesRow.getByText("0.120")).toBeInTheDocument();
    expect(glovesRow.getByText("1 pack to confirm")).toHaveAttribute("data-tone", "need");
    expect(glovesRow.getByText("3")).toBeInTheDocument();
    expect(within(row("Napkins")).getByTitle("The last comparable price is older than six months.")).toHaveTextContent("none");
    expect(within(row("Napkins")).getByText("per each")).toBeInTheDocument();
    expect(within(row("Wooden pallet")).getByText("size unknown")).toBeInTheDocument();

    expect(await screen.findByText("2 supplier lines are not matched to an item")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Match in Check" })).toHaveAttribute("href", "/review?review_kind=item_match");

    fireEvent.click(screen.getByRole("button", { name: "Packs to confirm 2" }));
    expect(screen.queryByText("Napkins")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "No baseline 2" }));
    expect(screen.queryByText("Nitrile gloves")).toBeNull();
    expect(screen.getByText("Napkins")).toBeInTheDocument();
  });

  it("a search that matches nothing says how many items it hides and clears", async () => {
    serve({});
    renderAt("/items");
    await screen.findByText("Nitrile gloves");

    fireEvent.change(screen.getByLabelText("Search items"), { target: { value: "olive" } });
    expect(await screen.findByText('No item is named like "olive".')).toBeInTheDocument();
    expect(screen.getByText("3 items are hidden by this search.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Clear search" }));
    expect(screen.getByLabelText("Search items")).toHaveValue("");
    expect(await screen.findByText("Nitrile gloves")).toBeInTheDocument();
  });

  it("a refresh that fails keeps the rows and says when they loaded", async () => {
    serve({});
    const { queryClient } = renderAt("/items");
    await screen.findByText("Nitrile gloves");

    serve({ failItems: true });
    await queryClient.refetchQueries({ queryKey: ["items"] });

    expect(await screen.findByText(/^Couldn't refresh items: no answer from the server\. Showing what loaded at/)).toBeInTheDocument();
    expect(screen.getByText("Nitrile gloves")).toBeInTheDocument();
  });

  it("selecting an item opens it beside the list with its evidence, and keeps the search", async () => {
    serve({});
    const { router } = renderAt("/items");
    await screen.findByText("Nitrile gloves");
    fireEvent.change(screen.getByLabelText("Search items"), { target: { value: "glov" } });
    await waitFor(() => {
      expect(screen.queryByText("Napkins")).toBeNull();
    });

    fireEvent.click(row("Nitrile gloves"));

    const detail = await screen.findByRole("article", { name: "Nitrile gloves" });
    expect(router.state.location.pathname).toBe(`/items/${GLOVES}`);
    expect(screen.getByLabelText("Search items")).toHaveValue("glov");
    expect(row("Nitrile gloves")).toHaveAttribute("aria-current", "page");
    expect(within(detail).getByText("Priced per each · Gloves")).toBeInTheDocument();
    const baseline = within(within(detail).getByText("Baseline").closest("div") ?? detail);
    expect(baseline.getByText("0.120")).toBeInTheDocument();
    expect(baseline.getByText("USD each · INV-8812, Gloves Co, Sep 1, 2026")).toBeInTheDocument();
    const best = within(within(detail).getByText("Best price now").closest("div") ?? detail);
    expect(await best.findByText("0.110")).toBeInTheDocument();
    expect(best.getByText("Meridian Supplies · Q-1")).toBeInTheDocument();
    expect(within(detail).getByText("12,000")).toBeInTheDocument();
    expect(within(detail).getByText("1 comparable")).toBeInTheDocument();
    expect(within(detail).getByText("No prices yet.")).toBeInTheDocument();
    expect(within(detail).getByRole("link", { name: "Add documents" })).toHaveAttribute("href", "/documents");
  });

  it("confirms a pack size typed beside its button", async () => {
    serve({});
    mocks.POST.mockResolvedValue({ data: {} });
    renderAt(`/items/${GLOVES}`);

    const units = await screen.findByLabelText("Units per pack for case");
    fireEvent.change(units, { target: { value: "1000" } });
    fireEvent.click(screen.getByRole("button", { name: "Confirm" }));

    await waitFor(() => {
      expect(mocks.POST).toHaveBeenCalledWith("/packs/{pack_id}/confirm", {
        params: { path: { pack_id: `${GLOVES}-case` } },
        body: { units_per_pack: "1000" },
      });
    });
  });

  it("renames an item and keeps its declared volume", async () => {
    serve({});
    mocks.PUT.mockResolvedValue({ data: gloves });
    renderAt(`/items/${GLOVES}`);

    fireEvent.click(await screen.findByRole("button", { name: "Rename" }));
    fireEvent.change(screen.getByLabelText("Item name"), { target: { value: "Nitrile gloves, medium" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() => {
      expect(mocks.PUT).toHaveBeenCalledWith("/items/{item_id}", {
        params: { path: { item_id: GLOVES } },
        body: { name: "Nitrile gloves, medium", declared_annual_volume: "12000.000000" },
      });
    });
  });

  it("a link to a missing item says not found", async () => {
    serve({ item: new ApiError(404, "not_found", "Not found", undefined, undefined, undefined) });
    renderAt(`/items/${GLOVES}`);

    expect(await screen.findByRole("heading", { name: "Not found" })).toBeInTheDocument();
  });
});
