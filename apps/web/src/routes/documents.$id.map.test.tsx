import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { components } from "@/api/types";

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

function validation(body: {
  column_map: Record<string, string>;
  tax_convention: string;
}): MappingValidation {
  const required = TARGETS.filter((target) => target.required).map(
    (target) => target.key,
  );
  return {
    ok: false,
    missing_required: required.filter((key) => !(key in body.column_map)),
    unknown_columns: [],
    conflicts: [],
    warnings:
      body.tax_convention === "inclusive" && !("tax_rate" in body.column_map)
        ? ["inclusive prices need tax_rate to compute ex-tax"]
        : [],
    targets: TARGETS,
  };
}

beforeEach(() => {
  auth.role = "admin";
  window.localStorage.clear();
  mocks.GET.mockImplementation((path: string) => {
    if (path === "/documents/{document_id}/columns") {
      return Promise.resolve({
        data: { columns: ["Vendor SKU", "Tax %"], sample: [] },
      });
    }
    return Promise.resolve({ data: [] });
  });
  mocks.POST.mockImplementation(
    (
      _path: string,
      init: {
        body: { column_map: Record<string, string>; tax_convention: string };
      },
    ) => Promise.resolve({ data: validation(init.body) }),
  );
});

afterEach(() => {
  vi.clearAllMocks();
});

function renderScreen() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <MappingScreen documentId={documentId} />
    </QueryClientProvider>,
  );
}

describe("mapping screen targets", () => {
  it("renders optional targets in their own group and maps them", async () => {
    renderScreen();

    const sku = await screen.findByLabelText("Map supplier_sku");
    expect(screen.getByText("Optional targets")).toBeInTheDocument();
    expect(screen.getByLabelText("Map tax_rate")).toBeInTheDocument();

    fireEvent.change(sku, { target: { value: "Vendor SKU" } });
    expect(screen.getByLabelText("Map supplier_sku")).toHaveValue("Vendor SKU");
    await waitFor(() => {
      expect(mocks.POST).toHaveBeenCalledWith(
        "/import-mappings/validate",
        expect.objectContaining({
          body: expect.objectContaining({
            column_map: { supplier_sku: "Vendor SKU" },
          }) as unknown,
        }),
      );
    });
  });

  it("offers tax_rate when Inclusive is chosen", async () => {
    renderScreen();
    await screen.findByLabelText("Map supplier_sku");

    fireEvent.click(screen.getByRole("radio", { name: /inclusive/i }));
    expect(await screen.findByText(/need tax_rate/)).toBeInTheDocument();

    const taxRate = screen.getByLabelText("Map tax_rate");
    fireEvent.change(taxRate, { target: { value: "Tax %" } });
    await waitFor(() => {
      expect(screen.queryByText(/need tax_rate/)).not.toBeInTheDocument();
    });
  });
});

const SAVED = {
  id: "33333333-3333-7333-8333-333333333333",
  name: "PO mapping",
  template: "po",
  tax_convention: "exclusive",
  column_map: { supplier_sku: "Vendor SKU" },
};

function withSavedMappings(saved: unknown[]): void {
  mocks.GET.mockImplementation((path: string) => {
    if (path === "/documents/{document_id}/columns") {
      return Promise.resolve({
        data: { columns: ["Vendor SKU", "Tax %"], sample: [] },
      });
    }
    return Promise.resolve({ data: saved });
  });
}

describe("mapping screen roles", () => {
  it("tells a buyer with no saved mapping that an admin must save one, with no Start import", async () => {
    auth.role = "buyer";
    renderScreen();

    expect(
      await screen.findByText(/an admin must save a mapping for this file type/i),
    ).toBeInTheDocument();
    expect(await screen.findByLabelText("Map supplier_sku")).toBeDisabled();
    expect(
      screen.queryByRole("button", { name: /start import/i }),
    ).not.toBeInTheDocument();
  });

  it("lets a buyer start an import with a matching saved mapping, then lands on documents", async () => {
    auth.role = "buyer";
    withSavedMappings([SAVED]);
    mocks.POST.mockImplementation(
      (
        path: string,
        init: {
          body: { column_map: Record<string, string>; tax_convention: string };
        },
      ) => {
        if (path === "/imports") return Promise.resolve({ data: { id: "run" } });
        return Promise.resolve({
          data: { ...validation(init.body), ok: true, missing_required: [] },
        });
      },
    );
    renderScreen();

    fireEvent.change(await screen.findByLabelText("Saved mapping"), {
      target: { value: SAVED.id },
    });
    fireEvent.click(screen.getByRole("radio", { name: /exclusive/i }));
    const start = screen.getByRole("button", { name: /^start import$/i });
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
