import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => ({ GET: vi.fn(), POST: vi.fn() }));

vi.mock("@/lib/apiClient", () => ({ apiClient: mocks }));

import { UnmappedItems } from "./UnmappedItems";

const CATALOG = "01a0d208-c9c9-70d0-9c73-a8d46084e001";
const CANDIDATE = "01a0d208-c9c9-70d0-9c73-a8d46084e002";
const PACK = "01a0d208-c9c9-70d0-9c73-a8d46084e003";

const casePack = {
  id: PACK,
  pack_name: "case",
  units_per_pack: "6.000000",
  confirmed: true,
};

function renderIt(
  rows: unknown[],
  items: unknown[] = [{ id: CANDIDATE, name: "Olive oil" }],
): void {
  mocks.GET.mockImplementation((path: string) => {
    if (path === "/catalog-items/unmapped")
      return Promise.resolve({ data: rows });
    if (path === "/items") return Promise.resolve({ data: { items } });
    return Promise.reject(new Error(`unexpected ${path}`));
  });
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  render(
    <QueryClientProvider client={queryClient}>
      <UnmappedItems focusId={CATALOG} />
    </QueryClientProvider>,
  );
}

const row = {
  id: CATALOG,
  supplier_id: "s",
  supplier_name: "Apex",
  supplier_sku: "OO-6",
  description: "Olive oil 6 x 1l",
  review_item_id: null,
  candidates: [] as unknown[],
};

describe("UnmappedItems", () => {
  beforeEach(() => {
    mocks.GET.mockReset();
    mocks.POST.mockReset();
  });

  it("renders nothing when every item is mapped", async () => {
    renderIt([]);
    await waitFor(() => {
      expect(mocks.GET).toHaveBeenCalled();
    });
    expect(screen.queryByText(/Unmapped supplier items/)).toBeNull();
  });

  it("creates a canonical item with a pack for an unmapped row", async () => {
    mocks.POST.mockResolvedValue({ data: { id: CATALOG } });
    renderIt([row]);

    expect(
      await screen.findByText("Unmapped supplier items (1)"),
    ).toBeInTheDocument();
    fireEvent.change(
      screen.getByLabelText("New item name for Olive oil 6 x 1l"),
      {
        target: { value: "Olive oil" },
      },
    );
    fireEvent.change(screen.getByLabelText("Base unit for Olive oil 6 x 1l"), {
      target: { value: "l" },
    });
    fireEvent.change(screen.getByLabelText("Pack name for Olive oil 6 x 1l"), {
      target: { value: "case" },
    });
    fireEvent.change(
      screen.getByLabelText("Units per pack for Olive oil 6 x 1l"),
      { target: { value: "6" } },
    );
    fireEvent.click(screen.getByRole("button", { name: "Map" }));

    await waitFor(() => {
      expect(mocks.POST).toHaveBeenCalledWith(
        "/catalog-items/{catalog_item_id}/map",
        {
          params: { path: { catalog_item_id: CATALOG } },
          body: {
            create_item: {
              name: "Olive oil",
              base_unit: "l",
              pack_name: "case",
              units_per_pack: "6",
            },
          },
        },
      );
    });
  });

  it("picks the matcher's best candidate by default", async () => {
    mocks.POST.mockResolvedValue({ data: { id: CATALOG } });
    renderIt([
      {
        ...row,
        candidates: [
          { canonical_item_id: CANDIDATE, name: "Olive oil", score: 0.81 },
        ],
      },
    ]);

    expect(
      await screen.findByRole("option", { name: "Olive oil (match 0.81)" }),
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Map" }));

    await waitFor(() => {
      expect(mocks.POST).toHaveBeenCalledWith(
        "/catalog-items/{catalog_item_id}/map",
        {
          params: { path: { catalog_item_id: CATALOG } },
          body: { canonical_item_id: CANDIDATE },
        },
      );
    });
  });

  it("maps onto an existing item with its only confirmed pack by default (#759)", async () => {
    mocks.POST.mockResolvedValue({ data: { id: CATALOG } });
    renderIt(
      [
        {
          ...row,
          candidates: [
            { canonical_item_id: CANDIDATE, name: "Olive oil", score: 0.81 },
          ],
        },
      ],
      [{ id: CANDIDATE, name: "Olive oil", base_unit: "l", packs: [casePack] }],
    );

    const pack = await screen.findByRole("option", { name: "case (6 l)" });
    expect((pack as HTMLOptionElement).selected).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: "Map" }));

    await waitFor(() => {
      expect(mocks.POST).toHaveBeenCalledWith(
        "/catalog-items/{catalog_item_id}/map",
        {
          params: { path: { catalog_item_id: CATALOG } },
          body: { canonical_item_id: CANDIDATE, item_pack_id: PACK },
        },
      );
    });
  });

  it("maps onto an existing item with a new pack the person types", async () => {
    mocks.POST.mockResolvedValue({ data: { id: CATALOG } });
    renderIt(
      [
        {
          ...row,
          candidates: [
            { canonical_item_id: CANDIDATE, name: "Olive oil", score: 0.81 },
          ],
        },
      ],
      [{ id: CANDIDATE, name: "Olive oil", base_unit: "l", packs: [casePack] }],
    );

    await screen.findByRole("option", { name: "case (6 l)" });
    fireEvent.change(screen.getByLabelText("Pack for Olive oil 6 x 1l"), {
      target: { value: "__new_pack__" },
    });
    fireEvent.change(screen.getByLabelText("Pack name for Olive oil 6 x 1l"), {
      target: { value: "half case" },
    });
    fireEvent.change(
      screen.getByLabelText("Units per pack for Olive oil 6 x 1l"),
      { target: { value: "3" } },
    );
    fireEvent.click(screen.getByRole("button", { name: "Map" }));

    await waitFor(() => {
      expect(mocks.POST).toHaveBeenCalledWith(
        "/catalog-items/{catalog_item_id}/map",
        {
          params: { path: { catalog_item_id: CATALOG } },
          body: {
            canonical_item_id: CANDIDATE,
            new_pack: { pack_name: "half case", units_per_pack: "3" },
          },
        },
      );
    });
  });
});
