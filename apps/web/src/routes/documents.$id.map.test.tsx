import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { components } from "@/api/types";
import { withRouter } from "@/test/router";

type MappingValidation = components["schemas"]["MappingValidation"];

const mocks = vi.hoisted(() => ({ GET: vi.fn(), POST: vi.fn() }));
const auth = vi.hoisted((): { role: "admin" | "buyer" } => ({ role: "admin" }));
const navigate = vi.hoisted(() => vi.fn());

vi.mock("@/lib/apiClient", () => ({ apiClient: mocks }));
vi.mock("@tanstack/react-router", async (importOriginal) => {
  const actual = await importOriginal<object>();
  return { ...actual, useNavigate: () => navigate };
});
vi.mock("@/lib/auth", () => ({
  useRole: () => auth.role,
  isAdmin: (role: string | undefined) => role === "admin",
}));

import { MappingScreen } from "./documents.$id.map";

const documentId = "22222222-2222-7222-8222-222222222222";
const COLUMNS = [
  "PO Number",
  "Order Date",
  "Vendor",
  "Description",
  "Qty",
  "Rate",
  "Tax %",
];

const TARGETS: MappingValidation["targets"] = [
  { key: "description", label: "Description", required: true },
  { key: "ordered_at", label: "Order date", required: true },
  { key: "po_number", label: "PO number", required: true },
  { key: "quantity", label: "Quantity", required: true },
  { key: "supplier_name", label: "Supplier name", required: true },
  { key: "unit_price", label: "Unit price", required: true },
  { key: "currency", label: "Currency", required: false },
  { key: "site", label: "Site", required: false },
  { key: "supplier_sku", label: "Supplier SKU", required: false },
  { key: "tax_included", label: "Tax included", required: false },
  { key: "tax_rate", label: "Tax rate", required: false },
];

type ValidateBody = {
  column_map: Record<string, string>;
  tax_convention: string;
  currency_default?: string | null;
};

// Mirrors app/services/import_mapping.py for the rules these tests touch.
function validation(body: ValidateBody): MappingValidation {
  const required = TARGETS.filter((target) => target.required).map(
    (target) => target.key,
  );
  const missing = required.filter((key) => !(key in body.column_map));
  if (!("currency" in body.column_map) && !body.currency_default)
    missing.push("currency");
  return {
    ok: missing.length === 0,
    missing_required: missing,
    unknown_columns: [],
    conflicts: [],
    warnings:
      body.tax_convention === "inclusive" && !("tax_rate" in body.column_map)
        ? [
            "inclusive prices need tax_rate to compute ex-tax; rows will normalize as unresolved",
          ]
        : [],
    targets: TARGETS,
  };
}

function serve({
  meta = {},
  saved = [],
}: { meta?: Record<string, unknown>; saved?: unknown[] } = {}): void {
  mocks.GET.mockImplementation((path: string) => {
    if (path === "/documents/{document_id}/columns") {
      return Promise.resolve({
        data: {
          columns: COLUMNS,
          sample: [{ "PO Number": "PO-58812", Qty: "400" }],
          row_count: 1204,
        },
      });
    }
    if (path === "/documents/{document_id}") {
      return Promise.resolve({
        data: {
          id: documentId,
          filename: "apex.csv",
          display_name: "apex.csv",
          kind: "po",
          meta,
        },
      });
    }
    if (path === "/settings/display") {
      return Promise.resolve({
        data: { timezone: "UTC", base_currency: "USD" },
      });
    }
    return Promise.resolve({ data: saved });
  });
  mocks.POST.mockImplementation(
    (path: string, init: { body: ValidateBody }) => {
      if (path === "/imports") return Promise.resolve({ data: { id: "run" } });
      if (path === "/import-mappings")
        return Promise.resolve({ data: { id: "mapping" } });
      return Promise.resolve({ data: validation(init.body) });
    },
  );
}

beforeEach(() => {
  auth.role = "admin";
  window.localStorage.clear();
  serve();
});

afterEach(() => {
  vi.clearAllMocks();
});

function renderScreen() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    withRouter(
      <QueryClientProvider client={queryClient}>
        <MappingScreen documentId={documentId} />
      </QueryClientProvider>,
    ),
  );
}

function fieldOrder(): string[] {
  const table = screen.getByRole("table", { name: /apron fields/i });
  return within(table)
    .getAllByRole("rowheader")
    .map((header) => header.textContent);
}

describe("mapping screen", () => {
  it("takes the template from the upload choice and says so", async () => {
    serve({ meta: { kind_source: "user" } });
    renderScreen();

    expect(
      await screen.findByText("Purchase order, from your choice at upload"),
    ).toBeInTheDocument();
    expect(screen.queryByLabelText("Template")).not.toBeInTheDocument();
  });

  it("keeps the template picker when nobody chose a kind at upload", async () => {
    renderScreen();
    expect(await screen.findByLabelText("Template")).toHaveValue("po");
  });

  it("maps columns by name and lists the unmatched required fields first", async () => {
    renderScreen();

    expect(await screen.findByLabelText("Map PO number")).toHaveValue(
      "PO Number",
    );
    expect(screen.getByLabelText("Map Order date")).toHaveValue("Order Date");
    await waitFor(() => {
      expect(fieldOrder().slice(0, 4)).toEqual([
        "Quantity",
        "Supplier name",
        "Unit price",
        "Currency",
      ]);
    });
    expect(screen.getByText("· 3 matched")).toBeInTheDocument();
    // The file's every data row, from the API, before any import runs.
    expect(screen.getByText("· 1,204 rows")).toBeInTheDocument();
    expect(
      screen.getByText(
        "Map Quantity, Supplier name, Unit price and Currency to start.",
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Start import · 1,204 rows" }),
    ).toBeDisabled();
  });

  it("puts a picked field back among the matched ones", async () => {
    renderScreen();
    fireEvent.change(await screen.findByLabelText("Map Quantity"), {
      target: { value: "Qty" },
    });

    await waitFor(() => {
      expect(fieldOrder().slice(0, 3)).toEqual([
        "Supplier name",
        "Unit price",
        "Currency",
      ]);
    });
  });

  it("says in words that inclusive prices need a tax rate", async () => {
    renderScreen();
    await screen.findByLabelText("Map Quantity");

    fireEvent.click(screen.getByRole("radio", { name: /^inclusive\b/i }));
    expect(
      await screen.findByText(
        /without it, prices that include tax cannot be compared/i,
      ),
    ).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Map Tax rate"), {
      target: { value: "Tax %" },
    });
    await waitFor(() => {
      expect(
        screen.queryByText(/prices that include tax cannot be compared/i),
      ).not.toBeInTheDocument();
    });
  });

  it("starts the import once every field and the tax convention are set, then lands on documents", async () => {
    renderScreen();
    const pick = (field: string, value: string): void => {
      fireEvent.change(screen.getByLabelText(`Map ${field}`), {
        target: { value },
      });
    };
    await screen.findByLabelText("Map Quantity");
    pick("Quantity", "Qty");
    pick("Unit price", "Rate");
    pick("Supplier name", "Vendor");
    fireEvent.change(screen.getByLabelText("Map Currency"), {
      target: {
        value: screen
          .getByRole("option", { name: "Not in file, use USD" })
          .getAttribute("value"),
      },
    });
    expect(
      await screen.findByText("Choose a tax convention to continue."),
    ).toBeInTheDocument();

    fireEvent.click(screen.getByRole("radio", { name: /^exclusive\b/i }));
    const start = screen.getByRole("button", { name: /^start import/i });
    await waitFor(() => {
      expect(start).toBeEnabled();
    });
    fireEvent.click(start);

    await waitFor(() => {
      expect(navigate).toHaveBeenCalledWith({
        to: "/documents",
        search: { highlight: documentId },
      });
    });
    expect(mocks.POST).toHaveBeenCalledWith(
      "/import-mappings",
      expect.objectContaining({
        body: expect.objectContaining({
          currency_default: "USD",
          tax_convention: "exclusive",
        }) as unknown,
      }),
    );
  });
});

const SAVED = {
  id: "33333333-3333-7333-8333-333333333333",
  name: "PO mapping",
  template: "po",
  tax_convention: "exclusive",
  currency_default: "USD",
  column_map: {
    po_number: "PO Number",
    ordered_at: "Order Date",
    supplier_name: "Vendor",
    description: "Description",
    quantity: "Qty",
    unit_price: "Rate",
  },
};

describe("mapping screen roles", () => {
  it("tells a buyer with no saved mapping that an admin must save one, with no Start import", async () => {
    auth.role = "buyer";
    renderScreen();

    expect(
      await screen.findByText(
        /an admin must save a mapping for this file type/i,
      ),
    ).toBeInTheDocument();
    expect(await screen.findByLabelText("Map Supplier SKU")).toBeDisabled();
    expect(
      screen.queryByRole("button", { name: /start import/i }),
    ).not.toBeInTheDocument();
  });

  it("lets a buyer start an import with a matching saved mapping without saving a new one", async () => {
    auth.role = "buyer";
    serve({ saved: [SAVED] });
    renderScreen();

    fireEvent.change(await screen.findByLabelText("Saved mapping"), {
      target: { value: SAVED.id },
    });
    expect(screen.getByText(/suggested mapping shown/i)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("radio", { name: /^exclusive\b/i }));
    const start = screen.getByRole("button", { name: /^start import/i });
    await waitFor(() => {
      expect(start).toBeEnabled();
    });
    fireEvent.click(start);

    await waitFor(() => {
      expect(navigate).toHaveBeenCalledWith({
        to: "/documents",
        search: { highlight: documentId },
      });
    });
    expect(mocks.POST).not.toHaveBeenCalledWith(
      "/import-mappings",
      expect.anything(),
    );
  });
});

describe("mapping screen states", () => {
  it("keeps the draft and offers a retry when the columns fail to load", async () => {
    window.localStorage.setItem(
      `mapping.draft.${documentId}`,
      JSON.stringify({
        template: "po",
        columnMap: { quantity: "Qty" },
        currencyDefault: null,
        taxConvention: null,
        mappingName: "Kept",
      }),
    );
    mocks.GET.mockImplementation(() => Promise.reject(new Error("offline")));
    renderScreen();

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Your mapping so far is kept.",
    );
    expect(
      screen.getByRole("button", { name: "Try again" }),
    ).toBeInTheDocument();
    expect(
      window.localStorage.getItem(`mapping.draft.${documentId}`),
    ).toContain("Kept");
  });
});
