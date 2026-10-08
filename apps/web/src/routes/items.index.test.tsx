import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => ({ GET: vi.fn(), POST: vi.fn() }));

vi.mock("@/lib/apiClient", () => ({ apiClient: mocks }));
vi.mock("@tanstack/react-router", () => ({
  createFileRoute: () => (options: object) => ({
    ...options,
    useSearch: () => ({}),
  }),
  useNavigate: () => vi.fn(),
}));

import { ItemsPage } from "./items.index";

const GLOVES = "01a0d208-c9c9-70d0-9c73-a8d46084e101";
const NAPKINS = "01a0d208-c9c9-70d0-9c73-a8d46084e102";

function item(id: string, name: string, extra: object): object {
  return {
    id,
    tenant_id: "t",
    name,
    base_unit: "each",
    category: null,
    packs: [],
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z",
    ...extra,
  };
}

describe("ItemsPage", () => {
  it("the gloves row shows its baseline and supplier", async () => {
    mocks.GET.mockImplementation((path: string) => {
      if (path === "/items")
        return Promise.resolve({
          data: {
            items: [
              item(GLOVES, "Nitrile gloves", {
                declared_annual_volume: "12000.000000",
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
              }),
              item(NAPKINS, "Napkins", {
                declared_annual_volume: null,
                baseline: null,
                baseline_reason: "no eligible observation",
                supplier_count: 0,
              }),
            ],
            total: 2,
            limit: 200,
            offset: 0,
          },
        });
      if (path === "/catalog-items/unmapped")
        return Promise.resolve({ data: [] });
      if (path === "/items/{item_id}/price-history")
        return Promise.resolve({ data: { monthly: [] } });
      return Promise.reject(new Error(`unexpected ${path}`));
    });
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
    render(
      <QueryClientProvider client={queryClient}>
        <ItemsPage />
      </QueryClientProvider>,
    );

    const gloves = (await screen.findByText("Nitrile gloves")).closest("tr");
    if (gloves === null) throw new Error("no gloves row");
    const row = within(gloves);
    expect(row.getByText("0.120 USD")).toBeInTheDocument();
    expect(row.getByText(/INV-8812/)).toBeInTheDocument();
    expect(row.getByText(/Gloves Co/)).toBeInTheDocument();
    expect(row.getByText("12,000")).toBeInTheDocument();
    expect(row.getByText("3")).toBeInTheDocument();
    expect(document.body.innerHTML).not.toContain("#236 not built");

    const napkins = screen.getByText("Napkins").closest("tr");
    if (napkins === null) throw new Error("no napkins row");
    expect(
      within(napkins).getAllByTitle("no eligible observation")[0],
    ).toBeInTheDocument();
  });
});
