import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { ReactElement, ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { components } from "@/api/types";

const mocks = vi.hoisted(() => ({ GET: vi.fn() }));

vi.mock("@/lib/apiClient", () => ({ apiClient: { GET: mocks.GET } }));
// Links render as anchors with their params and search filled in, so targets can be asserted.
vi.mock("@tanstack/react-router", () => ({
  Link: ({
    to,
    params,
    search,
    children,
    className,
  }: {
    to: string;
    params?: Record<string, string>;
    search?: Record<string, string | undefined>;
    children: ReactNode;
    className?: string;
  }) => {
    const path = Object.entries(params ?? {}).reduce((href, [key, value]) => href.replace(`$${key}`, value), to);
    const query = new URLSearchParams(
      Object.entries(search ?? {}).filter((entry): entry is [string, string] => entry[1] !== undefined),
    ).toString();
    return (
      <a href={query === "" ? path : `${path}?${query}`} className={className}>
        {children}
      </a>
    );
  },
}));

import { ContractList, type ContractsSearch } from "./ContractList";
import { ContractRecord } from "./ContractRecord";
import { termSummary } from "./terms";

type Contract = components["schemas"]["ContractOut"];
type Constraint = components["schemas"]["ContractConstraintOut"];

const TENANT = "11111111-1111-7111-8111-111111111111";
const CON11 = "22222222-2222-7222-8222-222222222222";
const SUPPLIER = "33333333-3333-7333-8333-333333333333";
const DOCUMENT = "66666666-6666-7666-8666-666666666666";
const REVIEW = "55555555-5555-7555-8555-555555555555";
const NOW = "2026-10-12T00:00:00Z";

let nextId = 0;
function constraint(overrides: Partial<Constraint> = {}): Constraint {
  nextId += 1;
  return {
    id: `constraint-${nextId.toString()}`,
    tenant_id: TENANT,
    contract_id: CON11,
    kind: "price_adjustment",
    value: { cap_pct: "0.03", index: "CPI" },
    clause_text:
      "Prices may be adjusted once per contract year by no more than the change in CPI, capped at three percent (3%).",
    clause_ref: "4.2",
    page: 3,
    extraction_confidence: "0.99",
    created_at: NOW,
    updated_at: NOW,
    needs_review: false,
    review_item_id: null,
    used_by: [],
    ...overrides,
  };
}

function contract(overrides: Partial<Contract> = {}): Contract {
  return {
    id: CON11,
    tenant_id: TENANT,
    supplier_id: SUPPLIER,
    supplier_name: "Apex Packaging Co",
    document_id: DOCUMENT,
    reference: "CON-11",
    label: overrides.reference ?? "CON-11",
    effective_at: "2025-11-11",
    expires_at: "2026-11-10",
    constraints: [],
    created_at: NOW,
    updated_at: NOW,
    days_to_expiry: 29,
    renewal_notice_missed: false,
    renewal_notice_due: null,
    expiring_soon: true,
    expiry_status: "active",
    renewed_until: null,
    ...overrides,
  };
}

const APEX_TERMS = [
  constraint({ kind: "pricing", value: { basis: "fixed_list" }, clause_text: "Fixed list", clause_ref: null, page: 2 }),
  constraint({
    kind: "min_volume",
    value: { amount: "300000", currency: "USD", period: "year" },
    clause_text: "USD 300k/yr",
  }),
  constraint({ kind: "payment_terms", value: { net_days: 45, discount_pct: null, discount_days: null }, clause_text: "Payment is due forty-five (45) days from the date of a correct invoice.", clause_ref: "5.1", page: 4, needs_review: true, review_item_id: REVIEW }),
  constraint({
    kind: "renewal",
    value: { auto: true, term_months: 12, notice_days: 60 },
    clause_text: "This Agreement renews automatically for successive twelve (12) month terms.",
    clause_ref: "9.1",
    page: 7,
    used_by: [{ type: "rule", label: "Contract renewal alert" }],
  }),
  constraint({
    used_by: [
      { type: "rule", label: "Contract breach detector" },
      { type: "opportunity", id: "77777777-7777-7777-8777-777777777777", label: "Nitrile gloves, medium" },
    ],
  }),
  constraint({ kind: "confidentiality", value: { pricing_confidential: true }, clause_text: "Pricing is confidential.", clause_ref: "12.3", page: 9 }),
];

function api(contracts: Contract[], { detail, document }: { detail?: () => Promise<unknown>; document?: unknown } = {}): void {
  mocks.GET.mockImplementation((path: string) => {
    switch (path) {
      case "/settings/display":
        return Promise.resolve({ data: { timezone: "UTC", base_currency: "USD" } });
      case "/contracts":
        return Promise.resolve({ data: { items: contracts, total: contracts.length, limit: 200, offset: 0 } });
      case "/contracts/{contract_id}":
        return detail?.() ?? Promise.resolve({ data: contracts[0] });
      case "/documents/{document_id}":
        return Promise.resolve({ data: document });
      case "/documents/{document_id}/original":
        return Promise.resolve({ data: { url: "https://storage.example/con-11.pdf?sig", expires_at: NOW } });
      default:
        throw new Error(`Unexpected GET ${path}`);
    }
  });
}

function renderWith(ui: ReactElement): ReturnType<typeof render> {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

function List({ search = {}, onSearchChange = vi.fn(), onUpload = vi.fn() }: {
  search?: ContractsSearch;
  onSearchChange?: (patch: Partial<ContractsSearch>) => void;
  onUpload?: () => void;
}): ReactElement {
  return <ContractList search={search} onSearchChange={onSearchChange} selectedId={CON11} onUpload={onUpload} />;
}

beforeEach(() => {
  mocks.GET.mockReset();
});

describe("contract terms in words", () => {
  it("reads each stored value, else quotes the clause", () => {
    const summary = (overrides: Partial<Constraint>): string => termSummary(constraint(overrides), "Apex");
    expect(summary({ kind: "pricing", value: { basis: "fixed_list" } })).toBe("Fixed list");
    expect(summary({ kind: "min_volume", value: { amount: "300000", currency: "USD", period: "year" } })).toBe(
      "300,000 USD a year",
    );
    expect(summary({ kind: "payment_terms", value: { net_days: 30, discount_pct: "0.02", discount_days: 10 } })).toBe(
      "Net 30, 2% off if paid in 10 days",
    );
    expect(summary({ kind: "renewal", value: { auto: true, term_months: 12, notice_days: 60 } })).toBe(
      "Renews 12 months unless 60 days notice",
    );
    expect(summary({ kind: "price_adjustment", value: { index: "CPI", cap_pct: "0.03" } })).toBe("CPI-linked, at most 3%");
    expect(summary({ kind: "price_adjustment", value: { index: "fuel surcharge index", cap_pct: null } })).toBe(
      "Linked to fuel surcharge index",
    );
    expect(summary({ kind: "confidentiality", value: { pricing_confidential: true } })).toBe(
      "Pricing confidential, so Apex is never cited",
    );
    expect(summary({ kind: "pricing", value: { basis: "barter" }, clause_text: "Paid in kind" })).toBe("Paid in kind");
  });
});

describe("contract list", () => {
  it("rows show expiry, a missed notice and terms to review; tabs count them", async () => {
    api([
      contract({ renewal_notice_missed: true, constraints: [constraint({ needs_review: true })] }),
      contract({
        id: "con-9",
        reference: "CON-09",
        supplier_name: "Bluepeak Logistics",
        expires_at: "2026-12-31",
        days_to_expiry: 80,
        expiring_soon: false,
      }),
      contract({
        id: "unreferenced",
        reference: null,
        label: "Contract with Crestline Distribution, effective 2026-03-01",
        supplier_name: "Crestline Distribution",
        expires_at: "2027-02-28",
        days_to_expiry: 139,
        expiring_soon: false,
      }),
    ]);
    renderWith(<List />);

    expect(screen.getByRole("status", { name: "Loading contracts" })).toBeInTheDocument();
    const rows = await screen.findAllByTestId("contract-row");
    expect(rows[0]).toHaveTextContent("CON-11 · Apex Packaging Co");
    expect(rows[0]).toHaveTextContent("Expires Nov 10, 2026 · 29 days");
    expect(rows[0]).toHaveTextContent("notice window missed");
    expect(rows[0]).toHaveTextContent("1 term to review");
    expect(rows[0]).toHaveAttribute("aria-current", "true");
    expect(within(rows[0] as HTMLElement).getByRole("link")).toHaveAttribute("href", `/contracts/${CON11}`);
    expect(rows[1]).toHaveTextContent("Expires Dec 31, 2026 · 80 days");
    // A contract without a reference reads as its label, never an id (#621).
    expect(rows[2]).toHaveTextContent("Contract with Crestline Distribution");
    expect(screen.getByRole("button", { name: "All 3" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Expiring in 45 days 1" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Terms to review 1" })).toBeInTheDocument();
  });

  it("a filter that hides everything offers Show all", async () => {
    // The API decides the window; a contract 80 days out is not expiring soon (#798).
    api([contract({ days_to_expiry: 80, expiring_soon: false })]);
    const onSearchChange = vi.fn();
    renderWith(<List search={{ contracts_filter: "expiring" }} onSearchChange={onSearchChange} />);

    expect(await screen.findByText("No contract expires in the next 45 days.")).toBeInTheDocument();
    expect(screen.getByText("1 contract is hidden by this filter.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Show all" }));
    expect(onSearchChange).toHaveBeenCalledWith({ contracts_filter: undefined });
  });

  it("first day offers the upload", async () => {
    api([]);
    const onUpload = vi.fn();
    renderWith(<List onUpload={onUpload} />);

    expect(await screen.findByText("No contracts yet.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Upload contract" }));
    expect(onUpload).toHaveBeenCalled();
  });
});

describe("contract record", () => {
  it("shows dates, the missed notice, a short terms grid and every term quoted as written", async () => {
    api([contract({ renewal_notice_missed: true, renewal_notice_due: "2026-09-11", constraints: APEX_TERMS })]);
    const tab = { opener: {}, location: { href: "" }, close: vi.fn() };
    const open = vi.spyOn(window, "open").mockReturnValue(tab as unknown as Window);
    renderWith(<ContractRecord contractId={CON11} onUpload={vi.fn()} />);

    const heading = await screen.findByRole("heading", { name: "CON-11 · Apex Packaging Co" });
    expect(within(heading).getByRole("link", { name: "Apex Packaging Co" })).toHaveAttribute(
      "href",
      `/suppliers/${SUPPLIER}`,
    );
    expect(screen.getByText("Nov 11, 2025 to Nov 10, 2026 · expires in 29 days")).toBeInTheDocument();
    expect(screen.getByRole("note")).toHaveTextContent(
      "Renewal notice window missed. Notice was due Sep 11, 2026. It renews for 12 more months on Nov 10, 2026.",
    );
    expect(screen.getAllByRole("link", { name: "Open document" })[0]).toHaveAttribute(
      "href",
      `/documents?selected=${DOCUMENT}`,
    );

    const grid = screen.getByText("Minimum volume", { selector: "dt" }).closest("dl") as HTMLElement;
    expect(grid).toHaveTextContent("PricingFixed list");
    expect(grid).toHaveTextContent("Minimum volume300,000 USD a year");
    expect(grid).toHaveTextContent("PaymentNet 45");
    expect(grid).toHaveTextContent("RenewalRenews 12 months unless 60 days notice");
    expect(grid).toHaveTextContent("Price adjustmentCPI-linked, at most 3%");
    expect(grid).toHaveTextContent("ConfidentialityPricing confidential, so Apex Packaging Co is never cited");

    const terms = screen.getByRole("region", { name: "Terms APRON checks" });
    expect(terms).toHaveTextContent("quoted as written · 6");
    const adjustment = within(terms).getByText("Price adjustment").closest("li") as HTMLElement;
    expect(adjustment).toHaveTextContent("§4.2 · page 3");
    expect(adjustment).toHaveTextContent("capped at three percent (3%).");
    expect(adjustment).toHaveTextContent("Used by: Contract breach detector · saving on Nitrile gloves, medium");
    expect(within(adjustment).getByRole("link", { name: "saving on Nitrile gloves, medium" })).toHaveAttribute(
      "href",
      "/opportunities?id=77777777-7777-7777-8777-777777777777",
    );
    // The original opens in a new tab at the clause's page.
    fireEvent.click(within(adjustment).getByRole("button", { name: "Open at this clause" }));
    await waitFor(() => {
      expect(tab.location.href).toBe("https://storage.example/con-11.pdf?sig#page=3");
    });
    open.mockRestore();
    const payment = within(terms).getByText("Payment terms").closest("li") as HTMLElement;
    expect(payment).toHaveTextContent("Used by: nothing yet");
    expect(payment).toHaveTextContent("APRON is not sure it read this right");
    expect(within(payment).getByRole("link", { name: "Review this term" })).toHaveAttribute(
      "href",
      `/review?id=${REVIEW}`,
    );
  });

  it("still reading: the file's live step and a way to Documents", async () => {
    api([contract({ reference: "CON-15", supplier_name: "Meridian Supplies" })], {
      document: {
        id: DOCUMENT,
        tenant_id: TENANT,
        storage_key: "k",
        filename: "con-15.pdf",
        display_name: "con-15.pdf",
        mime: "application/pdf",
        size: 10,
        sha256: "a".repeat(64),
        source: "upload",
        supplier_id: SUPPLIER,
        kind: "contract",
        status: "classified",
        parent_document_id: null,
        message_id: null,
        raw_deleted_at: null,
        meta: {
          pipeline: {
            parse: { status: "completed", started_at: NOW, finished_at: NOW },
            classify: { status: "completed", started_at: NOW, finished_at: NOW },
            embed: { status: "running", started_at: new Date(Date.now() - 134_000).toISOString(), finished_at: null },
          },
        },
        created_at: NOW,
        updated_at: NOW,
        chunks_count: 0,
        children: [],
      },
    });
    renderWith(<ContractRecord contractId={CON11} onUpload={vi.fn()} />);

    expect(await screen.findByText(/^Reading clauses · 2:1\d$/)).toBeInTheDocument();
    expect(screen.getByText("Terms appear here as APRON reads them. You can leave; it keeps going.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open in Documents" })).toHaveAttribute(
      "href",
      `/documents?selected=${DOCUMENT}`,
    );
  });

  it("no terms found offers the file and a new upload", async () => {
    api([contract({ reference: "CON-12", supplier_name: "Nordic Labels AB" })], {
      document: {
        id: DOCUMENT,
        status: "extracted",
        kind: "contract",
        mime: "application/pdf",
        meta: {},
        created_at: NOW,
      },
    });
    const onUpload = vi.fn();
    renderWith(<ContractRecord contractId={CON11} onUpload={onUpload} />);

    expect(await screen.findByText("No terms read from this contract.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Upload again" }));
    expect(onUpload).toHaveBeenCalled();
    expect(screen.getAllByRole("link", { name: "Open document" }).length).toBeGreaterThan(0);
  });

  it("an old link to a missing contract says so", async () => {
    const { ApiError } = await import("@/api/client");
    api([], { detail: () => Promise.reject(new ApiError(404, "not_found", "Not found", undefined, undefined, undefined)) });
    renderWith(<ContractRecord contractId="gone" onUpload={vi.fn()} />);

    expect(await screen.findByText("This contract is not in your workspace.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Back to contracts" })).toHaveAttribute("href", "/contracts");
  });
});
