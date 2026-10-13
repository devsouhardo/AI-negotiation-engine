import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { ReactElement, ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { components } from "@/api/types";

const mocks = vi.hoisted(() => ({ GET: vi.fn(), PATCH: vi.fn(), role: "admin" }));

vi.mock("@/lib/apiClient", () => ({ apiClient: { GET: mocks.GET, PATCH: mocks.PATCH } }));
vi.mock("@/lib/auth", () => ({
  useRole: () => mocks.role,
  isAdmin: (role: string | undefined) => role === "admin",
}));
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

import { SupplierList, type SuppliersSearch } from "./SupplierList";
import { doNotCiteReason, SupplierRecord } from "./SupplierRecord";

type Schemas = components["schemas"];
type Row = Schemas["SupplierListRow"];
type Profile = Schemas["SupplierProfile"];
type Price = Schemas["SupplierPrice"];
type Document = Schemas["DocumentRead"];

const APEX = "11111111-1111-7111-8111-111111111111";
const NOW = "2026-10-12T10:00:00Z";

function row(overrides: Partial<Row> & Pick<Row, "id" | "name">): Row {
  return {
    score: "100.00",
    do_not_cite: false,
    below_minimum: false,
    spend_12m: {},
    item_count: 0,
    contract_count: 0,
    contract_reference: null,
    ...overrides,
  };
}

const ROWS: Row[] = [
  row({ id: "crestline", name: "Crestline Distribution", spend_12m: { USD: "96000.000000" }, item_count: 4, contract_count: 1, contract_reference: "CON-14" }),
  row({ id: APEX, name: "Apex Packaging Co", score: "99.00", do_not_cite: true, spend_12m: { USD: "56740.750000" }, item_count: 2, contract_count: 1, contract_reference: "CON-11" }),
  row({ id: "meridian", name: "Meridian Supplies", spend_12m: { USD: "18.400000" }, item_count: 3 }),
  row({ id: "nordic", name: "Nordic Labels AB", score: "54.00", below_minimum: true, item_count: 1 }),
  row({ id: "adventure", name: "Adventure Works", score: null, do_not_cite: true }),
  row({ id: "alpine", name: "Alpine Ski House", score: null, do_not_cite: true }),
  row({ id: "contoso", name: "Contoso", score: null, do_not_cite: true }),
];

function profile(overrides: Partial<Profile> = {}): Profile {
  return {
    supplier: { id: APEX, name: "Apex Packaging Co", score: "99.00", score_components: null, do_not_cite: true },
    spend_12m: { USD: "56740.750000" },
    invoice_count_12m: 14,
    item_count: 2,
    last_document_at: "2026-10-12T09:00:00Z",
    last_document_kind: "invoice",
    contacts: [
      {
        id: "c1",
        tenant_id: "t",
        supplier_id: APEX,
        email: "j.moreno@apexpack.example",
        name: "J. Moreno",
        source: "email",
        last_seen_at: null,
        created_at: NOW,
        updated_at: NOW,
      },
    ],
    contracts: [
      {
        id: "con-11",
        reference: "CON-11",
        effective_at: "2025-11-11",
        expires_at: "2026-11-10",
        has_confidentiality: true,
        price_cap_pct: "0.03",
        expiry_status: "active",
        renewed_until: null,
        renewal_notice_missed: true,
      },
    ],
    open_review_items: 1,
    do_not_cite_change: { source: "contract", at: "2025-11-11T12:00:00Z", actor_name: null },
    ...overrides,
  };
}

function price(overrides: Partial<Price> & Pick<Price, "canonical_item_id" | "item_name">): Price {
  return {
    base_unit: "each",
    observation_id: `obs-${overrides.canonical_item_id}`,
    observed_at: "2026-07-14T00:00:00Z",
    source_type: "invoice",
    document_id: null,
    quoted_price: "52.000000",
    quoted_unit: "box",
    currency: "USD",
    pack: { id: "pack-box", pack_name: "box", units_per_pack: "100", confirmed: true },
    normalized_unit_price: "0.520000",
    normalization_status: "normalized",
    unresolved_reasons: [],
    trend: ["0.545000", "0.540000", "0.520000"],
    ...overrides,
  };
}

function document(overrides: Partial<Document> & Pick<Document, "id">): Document {
  return {
    tenant_id: "t",
    storage_key: "k",
    filename: "file.pdf",
    display_name: "file.pdf",
    supplier_match: null,
    columns_to_map: null,
    mime: "application/pdf",
    size: 10,
    sha256: "a".repeat(64),
    source: "upload",
    supplier_id: APEX,
    kind: "quote",
    status: "extracted",
    parent_document_id: null,
    message_id: null,
    raw_deleted_at: null,
    meta: {},
    created_at: "2026-10-03T00:00:00Z",
    updated_at: NOW,
    ...overrides,
  };
}

type Api = {
  overview?: () => Promise<unknown>;
  profile?: () => Promise<unknown>;
  prices?: Price[];
  documents?: Document[];
};

function api({ overview, profile: readProfile, prices = [], documents = [] }: Api = {}): void {
  mocks.GET.mockImplementation((path: string) => {
    switch (path) {
      case "/settings/display":
        return Promise.resolve({ data: { timezone: "UTC", base_currency: "USD" } });
      case "/suppliers/overview":
        return overview?.() ?? Promise.resolve({ data: { items: ROWS, base_currency: "USD", score_minimum: 60 } });
      case "/suppliers/{supplier_id}/profile":
        return readProfile?.() ?? Promise.resolve({ data: profile() });
      case "/suppliers/{supplier_id}/prices":
        return Promise.resolve({ data: prices });
      case "/documents":
        return Promise.resolve({ data: { items: documents, total: documents.length + 5, limit: 4, offset: 0 } });
      case "/imports":
        return Promise.resolve({ data: [] });
      case "/review":
        return Promise.resolve({ data: [] });
      default:
        throw new Error(`Unexpected GET ${path}`);
    }
  });
}

function renderWith(ui: ReactElement): ReturnType<typeof render> {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  return render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

function List({ search = {}, onSearchChange = vi.fn(), selectedId }: {
  search?: SuppliersSearch;
  onSearchChange?: (patch: Partial<SuppliersSearch>) => void;
  selectedId?: string;
}): ReactElement {
  return <SupplierList search={search} onSearchChange={onSearchChange} selectedId={selectedId} />;
}

beforeEach(() => {
  mocks.GET.mockReset();
  mocks.PATCH.mockReset();
  mocks.role = "admin";
});

describe("supplier list", () => {
  it("keeps the API's spend order, counts each filter and folds suppliers with nothing bought", async () => {
    api();
    renderWith(<List selectedId={APEX} />);

    expect(screen.getByRole("status", { name: "Loading suppliers" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "All" })).toBeInTheDocument();

    const rows = await screen.findAllByTestId("supplier-row");
    expect(rows.map((element) => within(element).getByRole("link").textContent)).toEqual([
      expect.stringMatching(/^Crestline Distribution/),
      expect.stringMatching(/^Apex Packaging Co/),
      expect.stringMatching(/^Meridian Supplies/),
      expect.stringMatching(/^Nordic Labels AB/),
      expect.stringMatching(/^Adventure Works/),
      expect.stringMatching(/^Alpine Ski House/),
    ]);
    expect(screen.getByRole("button", { name: "All 7" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: "Not cited 4" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Below minimum 1" })).toBeInTheDocument();

    const apex = rows[1];
    expect(apex).toHaveAttribute("aria-current", "true");
    expect(apex).toHaveTextContent("CON-11 · 2 items · not cited");
    expect(apex).toHaveTextContent("56,740.75");
    expect(within(apex as HTMLElement).getByRole("link")).toHaveAttribute("href", `/suppliers/${APEX}`);
    expect(rows[2]).toHaveTextContent("no contract · 3 items");
    expect(rows[3]).toHaveTextContent("score below your 60 minimum");
    expect(within(rows[3] as HTMLElement).getByText("54")).toHaveClass("text-bad");

    expect(screen.getByRole("columnheader", { name: /No spend yet\s*3/ })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "1 more" }));
    expect(screen.getAllByTestId("supplier-row")).toHaveLength(7);
  });

  it("a filter tab narrows the list and an empty one offers Show all", async () => {
    api({
      overview: () =>
        Promise.resolve({ data: { items: ROWS.filter((r) => !r.below_minimum), base_currency: "USD", score_minimum: 60 } }),
    });
    const onSearchChange = vi.fn();
    renderWith(<List search={{ suppliers_filter: "below_minimum" }} onSearchChange={onSearchChange} />);

    expect(await screen.findByText("No supplier scores below your 60 minimum.")).toBeInTheDocument();
    expect(screen.getByText("6 suppliers are hidden by this filter.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Show all" }));
    expect(onSearchChange).toHaveBeenCalledWith({ suppliers_filter: undefined });
  });

  it("a search that finds nothing says how many it hides and clears", async () => {
    api();
    const onSearchChange = vi.fn();
    renderWith(<List search={{ suppliers_q: "acme" }} onSearchChange={onSearchChange} />);

    expect(await screen.findByText('No supplier is named like "acme".')).toBeInTheDocument();
    expect(screen.getByText("7 suppliers are hidden by this search.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Clear search" }));
    expect(onSearchChange).toHaveBeenCalledWith({ suppliers_q: undefined });
  });

  it("first day explains where suppliers come from", async () => {
    api({ overview: () => Promise.resolve({ data: { items: [], base_currency: "USD", score_minimum: 60 } }) });
    renderWith(<List />);

    expect(await screen.findByText("No suppliers yet.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Add documents" })).toHaveAttribute("href", "/documents");
    expect(screen.getByRole("link", { name: "Forward an email" })).toHaveAttribute("href", "/setup/email");
  });

  it("a failed refresh keeps the rows and says when they loaded", async () => {
    let calls = 0;
    api({
      overview: () => {
        calls += 1;
        return calls === 1
          ? Promise.resolve({ data: { items: ROWS, base_currency: "USD", score_minimum: 60 } })
          : Promise.reject(new TypeError("Failed to fetch"));
      },
    });
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={client}>
        <List />
      </QueryClientProvider>,
    );
    await screen.findAllByTestId("supplier-row");

    await client.refetchQueries({ queryKey: ["suppliers", "overview"] });

    expect(
      await screen.findByText(/^Couldn't refresh suppliers: no answer from the server\. Showing what loaded at \d\d:\d\d\.$/),
    ).toBeInTheDocument();
    expect(screen.getAllByTestId("supplier-row").length).toBeGreaterThan(0);
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });
});

describe("supplier record", () => {
  it("shows the score against the minimum, Do not cite with its reason, figures, contacts and contracts", async () => {
    api();
    renderWith(<SupplierRecord supplierId={APEX} />);

    expect(await screen.findByRole("heading", { name: "Apex Packaging Co" })).toBeInTheDocument();
    expect(screen.getByText("Last document Oct 12, 2026 · invoice")).toBeInTheDocument();
    expect(await screen.findByText("score · your minimum is 60")).toBeInTheDocument();

    const toggle = screen.getByRole("switch", { name: "Do not cite Apex Packaging Co" });
    expect(toggle).toBeChecked();
    expect(toggle).toBeEnabled();
    expect(
      screen.getByText(
        "On since Nov 11, 2025: CON-11 says pricing is confidential. Admins can change it; each change is written to the audit log.",
      ),
    ).toBeInTheDocument();

    expect(screen.getByText("56,740.75")).toBeInTheDocument();
    expect(screen.getByText("14")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Answer" })).toHaveAttribute("href", `/review?review_supplier=${APEX}`);
    expect(screen.getByText("j.moreno@apexpack.example")).toBeInTheDocument();
    const contracts = screen.getByRole("region", { name: "Contracts" });
    expect(within(contracts).getByRole("link", { name: "CON-11" })).toHaveAttribute("href", "/contracts/con-11");
    expect(contracts).toHaveTextContent("Nov 11, 2025 to Nov 10, 2026");
    expect(contracts).toHaveTextContent("notice window missed");
    expect(contracts).toHaveTextContent("price cap 3% · confidential");
  });

  it("a buyer sees the switch locked and who may change it", async () => {
    mocks.role = "buyer";
    api();
    renderWith(<SupplierRecord supplierId={APEX} />);

    const toggle = await screen.findByRole("switch", { name: "Do not cite Apex Packaging Co" });
    expect(toggle).toBeDisabled();
    expect(screen.getByText(/Only an admin can change this\.$/)).toBeInTheDocument();
  });

  it("a failed change says it was not saved and that the switch is still on", async () => {
    api();
    mocks.PATCH.mockRejectedValue(new TypeError("Failed to fetch"));
    renderWith(<SupplierRecord supplierId={APEX} />);

    fireEvent.click(await screen.findByRole("switch", { name: "Do not cite Apex Packaging Co" }));

    expect(
      await screen.findByText("Couldn't change Do not cite: the change was not saved. It is still on."),
    ).toBeInTheDocument();
    expect(screen.getByRole("switch", { name: "Do not cite Apex Packaging Co" })).toBeChecked();
    mocks.PATCH.mockResolvedValue({ data: { do_not_cite: false } });
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => {
      expect(mocks.PATCH).toHaveBeenLastCalledWith("/suppliers/{supplier_id}", {
        params: { path: { supplier_id: APEX } },
        body: { do_not_cite: false },
      });
    });
  });

  it("an old link to a missing supplier says so and links back", async () => {
    const { ApiError } = await import("@/api/client");
    api({ profile: () => Promise.reject(new ApiError(404, "not_found", "Not found", undefined, undefined, undefined)) });
    renderWith(<SupplierRecord supplierId="gone" />);

    expect(await screen.findByText("This supplier is not in your workspace.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Back to suppliers" })).toHaveAttribute("href", "/suppliers");
  });

  it("prices show the stored per-unit price, or that a pack waits with Confirm pack", async () => {
    api({
      prices: [
        price({ canonical_item_id: "gloves", item_name: "Nitrile gloves, medium" }),
        price({
          canonical_item_id: "box",
          item_name: "Corrugated box 400x300x300 SW",
          quoted_price: "31.250000",
          quoted_unit: "bundle",
          pack: { id: "pack-bundle", pack_name: "bundle", units_per_pack: null, confirmed: false },
          normalized_unit_price: null,
          normalization_status: "unresolved",
          unresolved_reasons: ["pack_unconfirmed"],
          trend: [],
        }),
        price({
          canonical_item_id: "film",
          item_name: "Stretch film",
          normalized_unit_price: null,
          normalization_status: "pending",
          trend: [],
        }),
      ],
    });
    renderWith(<SupplierRecord supplierId={APEX} />);

    const prices = await screen.findByRole("region", { name: "Prices from Apex Packaging Co" });
    const gloves = (await within(prices).findByText("Nitrile gloves, medium")).closest("tr") as HTMLElement;
    expect(gloves).toHaveTextContent("52.00 USD / box");
    expect(gloves).toHaveTextContent("0.520 each");
    expect(within(gloves).getByTestId("sparkline")).toBeInTheDocument();
    expect(within(gloves).getByRole("link", { name: "Nitrile gloves, medium" })).toHaveAttribute("href", "/items/gloves");

    const box = within(prices).getByText("Corrugated box 400x300x300 SW").closest("tr") as HTMLElement;
    expect(box).toHaveTextContent("31.25 USD / bundle");
    expect(box).toHaveTextContent("pack size not confirmed");
    expect(within(box).getByRole("link", { name: "Confirm pack" })).toHaveAttribute("href", "/items/box");
    // A price whose pack is not confirmed shows no per-unit number.
    expect(box).not.toHaveTextContent(/0\.\d{3}/);

    const film = within(prices).getByText("Stretch film").closest("tr") as HTMLElement;
    expect(film).toHaveTextContent("normalizing");
  });

  it("documents from the supplier show their state and link to all of them", async () => {
    api({
      documents: [
        document({
          id: "held",
          display_name: "Invoice from Apex Packaging",
          kind: "email",
          mime: "message/rfc822",
          source: "email",
          status: "quarantined",
          created_at: "2026-10-12T08:00:00Z",
        }),
        document({ id: "quote", display_name: "Apex quote Q-2291.pdf", meta: { extraction: { lines: [1, 2, 3, 4, 5, 6] } } }),
      ],
    });
    renderWith(<SupplierRecord supplierId={APEX} />);

    const documents = await screen.findByRole("region", { name: "Documents" });
    const held = (await within(documents).findByText("Invoice from Apex Packaging")).closest("li") as HTMLElement;
    expect(held).toHaveTextContent("Held for safety");
    expect(within(held).getByRole("link", { name: "Review sender" })).toHaveAttribute("href", "/review");
    expect(within(held).getByRole("link", { name: "Invoice from Apex Packaging" })).toHaveAttribute(
      "href",
      "/documents?selected=held",
    );
    expect(within(documents).getByText("6 price lines")).toBeInTheDocument();
    expect(within(documents).getByRole("link", { name: "All 7 in Documents" })).toHaveAttribute(
      "href",
      `/documents?supplier_id=${APEX}`,
    );
  });
});

describe("do not cite reason", () => {
  it("names the confidential contract, the person who set it, or the default", () => {
    expect(doNotCiteReason(profile(), "UTC")).toBe("On since Nov 11, 2025: CON-11 says pricing is confidential.");
    expect(
      doNotCiteReason(
        profile({
          contracts: [],
          do_not_cite_change: { source: "person", at: "2026-10-02T09:00:00Z", actor_name: "Lena Fischer" },
        }),
        "UTC",
      ),
    ).toBe("On since Oct 2, 2026: set by Lena Fischer.");
    expect(doNotCiteReason(profile({ contracts: [], do_not_cite_change: null }), "UTC")).toBe(
      "New suppliers start not cited.",
    );
    expect(
      doNotCiteReason(
        profile({
          supplier: { id: APEX, name: "Apex", score: null, score_components: null, do_not_cite: false },
          do_not_cite_change: null,
        }),
        "UTC",
      ),
    ).toBeUndefined();
  });
});
