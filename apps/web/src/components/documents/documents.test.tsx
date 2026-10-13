import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { ReactElement } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { components } from "@/api/types";
import { withRouter } from "@/test/router";

const mocks = vi.hoisted(() => ({ GET: vi.fn(), DELETE: vi.fn(), PATCH: vi.fn(), role: "admin" }));

vi.mock("@/lib/apiClient", () => ({ apiClient: { GET: mocks.GET, DELETE: mocks.DELETE, PATCH: mocks.PATCH } }));
vi.mock("@/lib/auth", () => ({
  useRole: () => mocks.role,
  isAdmin: (role: string | undefined) => role === "admin",
}));

import { DocumentDetail } from "./DocumentDetail";
import { DocumentsTable, documentsRefetchInterval } from "./DocumentsTable";
import { ImportProgress } from "./ImportProgress";

type Document = components["schemas"]["DocumentRead"];
type ImportRun = components["schemas"]["ImportRunRead"];
type ImportReport = components["schemas"]["ImportReport"];

const tenantId = "11111111-1111-7111-8111-111111111111";
const documentId = "22222222-2222-7222-8222-222222222222";
const importId = "33333333-3333-7333-8333-333333333333";

function documentFixture(overrides: Partial<Document> = {}): Document {
  return {
    id: documentId,
    tenant_id: tenantId,
    storage_key: "tenant/documents/quote.pdf",
    filename: "quote.pdf",
    display_name: "quote.pdf",
    supplier_match: null,
    columns_to_map: null,
    mime: "application/pdf",
    size: 120,
    sha256: "a".repeat(64),
    source: "upload",
    supplier_id: null,
    kind: "quote",
    status: "extracted",
    parent_document_id: null,
    message_id: null,
    raw_deleted_at: null,
    meta: {},
    created_at: "2026-09-14T00:00:00Z",
    updated_at: "2026-09-14T00:00:00Z",
    ...overrides,
  };
}

function importFixture(status = "done"): ImportRun {
  return {
    id: importId,
    tenant_id: tenantId,
    document_id: documentId,
    mapping_id: "44444444-4444-7444-8444-444444444444",
    job_id: null,
    status,
    rows_total: 4,
    inserted: 2,
    updated: 0,
    skipped: 1,
    rejected: 1,
    started_at: "2026-09-14T00:00:00Z",
    finished_at: status === "done" ? "2026-09-14T00:01:00Z" : null,
    error: null,
  };
}

function reportFixture(status: string, rejected: number): ImportReport {
  return {
    status,
    template: "po",
    error: null,
    counts: { rows: 4, inserted: 2, updated: 0, skipped: 1, rejected },
    by_reason: rejected > 0 ? { bad_number: rejected } : {},
    started_at: "2026-09-14T00:00:00Z",
    finished_at: status === "done" ? "2026-09-14T00:01:00Z" : null,
    duration_ms: status === "done" ? 60_000 : null,
    sample_rejections: [],
  };
}

const held = documentFixture({
  id: "held",
  display_name: "Invoice from Apex Packaging",
  filename: "apex.eml",
  kind: "email",
  mime: "message/rfc822",
  source: "email",
  status: "quarantined",
  meta: {
    status_reason: "display_name_claims_known_supplier",
    original_from: { display_name: "Apex Packaging", address: "billing@apex-pack.example" },
  },
});
const sheet = documentFixture({
  id: "sheet",
  filename: "po.csv",
  display_name: "po.csv",
  mime: "text/csv",
  kind: "po",
  status: "classified",
});
const reading = documentFixture({
  id: "reading",
  filename: "crestline.pdf",
  display_name: "crestline.pdf",
  status: "received",
});
const done = documentFixture({ id: "done", filename: "bluepeak.pdf", display_name: "bluepeak.pdf" });
const counts = { total: 44, needs_you: 2, held: 1, failed: 1, working: 4, done: 36 };

type Api = { documents?: () => Document[]; detail?: Document & { children: Document[]; chunks_count: number } };

function serve({ documents = () => [held, sheet, reading, done], detail }: Api = {}): void {
  mocks.GET.mockImplementation((path: string) => {
    if (path === "/documents") {
      const items = documents();
      return Promise.resolve({ data: { items, total: items.length, limit: 50, offset: 0 } });
    }
    if (path === "/documents/counts") return Promise.resolve({ data: counts });
    if (path === "/documents/{document_id}") return Promise.resolve({ data: detail });
    if (path === "/documents/{document_id}/original")
      return Promise.resolve({ data: { url: "https://storage.example/quote.pdf?sig", expires_at: "2026-09-14T00:05:00Z" } });
    if (path === "/imports") return Promise.resolve({ data: [] });
    if (path === "/suppliers") return Promise.resolve({ data: { items: [], total: 0, limit: 200, offset: 0 } });
    if (path === "/review")
      return Promise.resolve({ data: [{ id: "r1", subject_type: "document", subject_id: "held" }] });
    if (path === "/settings/display") return Promise.resolve({ data: { timezone: "UTC" } });
    if (path === "/ingest/address") return Promise.resolve({ data: { ingest_address: "in+key@in.apron.example" } });
    throw new Error(`Unexpected GET ${path}`);
  });
}

function renderWithQuery(ui: ReactElement) {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  return render(withRouter(<QueryClientProvider client={queryClient}>{ui}</QueryClientProvider>));
}

function only<T>(items: readonly T[]): T {
  const [item] = items;
  if (item === undefined) throw new Error("Nothing found");
  return item;
}

const listCall = () =>
  mocks.GET.mock.calls.find(([path]) => path === "/documents")?.[1] as { params: { query: Record<string, unknown> } };

describe("documents inbox", () => {
  beforeEach(() => {
    mocks.GET.mockReset();
    mocks.DELETE.mockReset();
    mocks.role = "admin";
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("groups rows into Needs you, Working and Done, each with its sentence and button", async () => {
    serve();
    renderWithQuery(<DocumentsTable search={{}} onSearchChange={vi.fn()} />);

    const table = await screen.findByTestId("documents-table");
    const section = (header: RegExp): HTMLElement => {
      const body = within(table).getByRole("columnheader", { name: header }).closest("tbody");
      if (body === null) throw new Error("No section");
      return body;
    };
    const needs = section(/Needs you\s*4/);
    const working = section(/Working\s*4/);
    const finished = section(/Done\s*36/);

    const heldRow = within(needs).getByRole("row", { name: /Invoice from Apex Packaging/ });
    expect(heldRow).toHaveTextContent("Held for safety");
    expect(heldRow).toHaveTextContent(
      "Claims to be Apex Packaging, sent from apex-pack.example, which is not their domain.",
    );
    expect(within(heldRow).getByRole("link", { name: "Review sender" })).toHaveAttribute("href", "/review?id=r1");
    const sheetRow = within(needs).getByRole("row", { name: /po\.csv/ });
    expect(within(sheetRow).getByRole("link", { name: "Map columns" })).toHaveAttribute("href", "/documents/sheet/map");

    expect(within(working).getByRole("row", { name: /crestline\.pdf/ })).toHaveTextContent("Queued");
    expect(within(working).getByRole("img", { name: /steps done/ })).toBeInTheDocument();
    expect(within(finished).getByRole("row", { name: /bluepeak\.pdf/ })).toHaveTextContent("Done");
  });

  it("tabs carry counts and pick a group; a group tab asks the API for its groups", async () => {
    serve({ documents: () => [held] });
    const onSearchChange = vi.fn();
    renderWithQuery(<DocumentsTable search={{ group: "needs_you" }} onSearchChange={onSearchChange} />);

    await screen.findByTestId("documents-table");
    expect(listCall().params.query.group).toEqual(["needs_you", "held", "failed"]);
    expect(screen.getByRole("button", { name: /Needs you\s*4/ })).toHaveAttribute("aria-pressed", "true");
    expect(screen.queryByRole("columnheader")).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: /^Working/ }));
    expect(onSearchChange).toHaveBeenCalledWith({ group: "working" });
    fireEvent.click(screen.getByRole("button", { name: /Invoice from Apex/ }));
    expect(onSearchChange).toHaveBeenCalledWith({ selected: "held" });
  });

  it("filters live in one Filter control and keep the URL params", async () => {
    serve();
    const onSearchChange = vi.fn();
    renderWithQuery(<DocumentsTable search={{ source: "email" }} onSearchChange={onSearchChange} />);

    await screen.findByTestId("documents-table");
    expect(listCall().params.query.source).toBe("email");
    expect(screen.getByText(/Filter · 1/)).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Status filter"), { target: { value: "quarantined" } });
    expect(onSearchChange).toHaveBeenCalledWith({ status: "quarantined" });
    fireEvent.change(screen.getByLabelText("Type filter"), { target: { value: "" } });
    expect(onSearchChange).toHaveBeenCalledWith({ kind: undefined });
  });

  it("first run explains how documents arrive; a filtered empty list offers Clear filters", async () => {
    serve({ documents: () => [] });
    const first = renderWithQuery(<DocumentsTable search={{}} onSearchChange={vi.fn()} />);
    expect(await screen.findByText("No documents yet.")).toBeInTheDocument();
    first.unmount();

    const onSearchChange = vi.fn();
    renderWithQuery(<DocumentsTable search={{ kind: "invoice" }} onSearchChange={onSearchChange} />);
    expect(await screen.findByText("No documents match these filters.")).toBeInTheDocument();
    fireEvent.click(only(screen.getAllByRole("button", { name: "Clear filters" })));
    expect(onSearchChange).toHaveBeenCalledWith({
      kind: undefined,
      status: undefined,
      source: undefined,
      supplier_id: undefined,
    });
  });

  it("documents list polls while a row is in flight and slows to 30 s once rows are terminal", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    let current = documentFixture({ status: "received" });
    serve({ documents: () => [current] });
    const listCalls = (): number => mocks.GET.mock.calls.filter(([path]) => path === "/documents").length;

    renderWithQuery(<DocumentsTable search={{}} onSearchChange={vi.fn()} />);
    await screen.findByTestId("documents-table");
    expect(listCalls()).toBe(1);

    await vi.advanceTimersByTimeAsync(3100);
    await waitFor(() => {
      expect(listCalls()).toBe(2);
    });

    current = documentFixture({ status: "extracted" });
    await vi.advanceTimersByTimeAsync(3100);
    await waitFor(() => {
      expect(listCalls()).toBe(3);
    });

    await vi.advanceTimersByTimeAsync(10_000);
    expect(listCalls()).toBe(3);

    await vi.advanceTimersByTimeAsync(20_100);
    await waitFor(() => {
      expect(listCalls()).toBe(4);
    });
  });

  it("documents refetch interval follows rows that are still working", () => {
    expect(documentsRefetchInterval([])).toBe(30_000);
    expect(documentsRefetchInterval([documentFixture({ status: "received" })])).toBe(3000);
    expect(documentsRefetchInterval([documentFixture({ status: "parsed" })])).toBe(3000);
    expect(documentsRefetchInterval([documentFixture({ status: "classified" })])).toBe(3000);
    // A spreadsheet waiting for its mapping is not moving; it waits on a person.
    expect(documentsRefetchInterval([sheet])).toBe(30_000);
    expect(documentsRefetchInterval([documentFixture({ status: "extracted" })])).toBe(30_000);
    expect(documentsRefetchInterval([documentFixture({ status: "quarantined" })])).toBe(30_000);
    expect(
      documentsRefetchInterval([
        documentFixture({ status: "review", meta: { pipeline: { extract: { status: "running" } } } }),
      ]),
    ).toBe(3000);
  });
});

describe("document detail", () => {
  beforeEach(() => {
    mocks.GET.mockReset();
    mocks.DELETE.mockReset();
    mocks.PATCH.mockReset();
    mocks.role = "admin";
  });

  it("shows how the type was decided and every step from meta.pipeline", async () => {
    const stage = (status: string, started: string, finished: string | null) => ({
      status,
      started_at: `2026-09-14T00:00:${started}Z`,
      finished_at: finished === null ? null : `2026-09-14T00:00:${finished}Z`,
      error: null,
    });
    serve({
      detail: {
        ...documentFixture({
          kind: "contract",
          status: "classified",
          meta: {
            kind_source: "user",
            injection_signals: [{ category: "role_marker" }],
            pipeline: {
              extract: stage("running", "09", null),
              parse: stage("completed", "01", "03"),
              classify: stage("completed", "03", "04"),
            },
          },
        }),
        children: [],
        chunks_count: 0,
      },
    });
    renderWithQuery(<DocumentDetail documentId={documentId} onSelect={vi.fn()} onClose={vi.fn()} />);

    const steps = await screen.findByRole("list", { name: "Steps" });
    const items = within(steps).getAllByRole("listitem");
    expect(items.map((item) => item.dataset.state)).toEqual(["done", "done", "skipped", "current"]);
    expect(items[1]).toHaveTextContent(/Read text\s*00:00:01\s*2 s/);
    expect(items[2]).toHaveTextContent("Identify skippedyou chose Contract");
    expect(items[3]).toHaveTextContent(/Reading clauses.*00:00:09/);
    expect(screen.getByText(/· you chose/)).toBeInTheDocument();
    expect(screen.getByText(/Instruction-like content/)).toBeInTheDocument();
    expect(screen.getByText(/so far · checked every 3 s/)).toBeInTheDocument();
  });

  it("a held file links its review, and only an admin may remove it after confirming", async () => {
    mocks.DELETE.mockResolvedValue({});
    serve({ detail: { ...held, children: [], chunks_count: 0 } });
    const onClose = vi.fn();
    const view = renderWithQuery(<DocumentDetail documentId="held" onSelect={vi.fn()} onClose={onClose} />);

    expect(await screen.findByRole("link", { name: "Review sender" })).toHaveAttribute("href", "/review?id=r1");
    fireEvent.click(screen.getByRole("button", { name: "Remove" }));
    expect(mocks.DELETE).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Remove for good" }));
    await waitFor(() => {
      expect(onClose).toHaveBeenCalled();
    });
    expect(mocks.DELETE).toHaveBeenCalledWith("/documents/{document_id}", {
      params: { path: { document_id: "held" } },
    });
    view.unmount();

    mocks.role = "buyer";
    renderWithQuery(<DocumentDetail documentId="held" onSelect={vi.fn()} onClose={vi.fn()} />);
    expect(await screen.findByText("An admin can remove it.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Remove" })).toBeNull();
    // A held file keeps its type.
    expect(screen.queryByRole("button", { name: "Change type" })).toBeNull();
  });

  it("says how the supplier matched, changes the type, and opens the original in a new tab", async () => {
    mocks.PATCH.mockResolvedValue({});
    const tab = { opener: {}, location: { href: "" }, close: vi.fn() };
    const open = vi.spyOn(window, "open").mockReturnValue(tab as unknown as Window);
    serve({
      detail: {
        ...documentFixture({
          kind: "invoice",
          status: "review",
          supplier_id: "55555555-5555-7555-8555-555555555555",
          supplier_match: "sender_domain",
        }),
        children: [],
        chunks_count: 0,
      },
    });
    renderWithQuery(<DocumentDetail documentId={documentId} onSelect={vi.fn()} onClose={vi.fn()} />);

    expect(await screen.findByText(/· matched by sender domain/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Change type" }));
    const picker = screen.getByRole("form", { name: "Change type" });
    // A PDF can be a quote, an invoice or a contract, nothing a spreadsheet would be.
    expect(within(picker).getAllByRole("option").map((option) => option.textContent)).toEqual([
      "Quote",
      "Invoice",
      "Contract",
    ]);
    expect(within(picker).getByRole("button", { name: "Change" })).toBeDisabled();
    fireEvent.change(within(picker).getByRole("combobox", { name: "Type" }), { target: { value: "quote" } });
    fireEvent.click(within(picker).getByRole("button", { name: "Change" }));
    await waitFor(() => {
      expect(screen.queryByRole("form", { name: "Change type" })).toBeNull();
    });
    expect(mocks.PATCH).toHaveBeenCalledWith("/documents/{document_id}", {
      params: { path: { document_id: documentId } },
      body: { kind: "quote" },
    });

    fireEvent.click(screen.getByRole("button", { name: "Open original" }));
    await waitFor(() => {
      expect(tab.location.href).toBe("https://storage.example/quote.pdf?sig");
    });
    expect(open).toHaveBeenCalledWith("", "_blank");
    expect(tab.opener).toBeNull();
    open.mockRestore();
  });

  it("a spreadsheet waiting for its mapping says how many columns are left", async () => {
    serve({ detail: { ...sheet, columns_to_map: 2, children: [], chunks_count: 0 } });
    renderWithQuery(<DocumentDetail documentId="sheet" onSelect={vi.fn()} onClose={vi.fn()} />);

    expect(await screen.findByRole("link", { name: "Map 2 columns" })).toHaveAttribute("href", "/documents/sheet/map");
    expect(screen.getByText("2 required fields have no column yet. Map them and the import starts.")).toBeInTheDocument();
  });
});

describe("import progress", () => {
  beforeEach(() => {
    mocks.GET.mockReset();
  });

  it("rejected download only when rejected > 0", async () => {
    mocks.GET.mockResolvedValueOnce({ data: reportFixture("done", 2) });
    const firstView = renderWithQuery(<ImportProgress run={importFixture()} />);

    // A button, not a link: the file needs the bearer token a plain link cannot send.
    expect(await screen.findByRole("button", { name: /download rejected rows/i })).toBeInTheDocument();

    firstView.unmount();
    mocks.GET.mockReset();
    mocks.GET.mockResolvedValue({ data: reportFixture("done", 0) });
    renderWithQuery(<ImportProgress run={importFixture()} />);

    await waitFor(() => {
      expect(screen.queryByRole("button", { name: /download rejected rows/i })).not.toBeInTheDocument();
    });
  });

  it("polls only while import running", async () => {
    const { importRefetchInterval } = await import("./ImportProgress");
    expect(importRefetchInterval("queued")).toBe(3000);
    expect(importRefetchInterval("running")).toBe(3000);
    expect(importRefetchInterval("done")).toBe(false);
    expect(importRefetchInterval("failed")).toBe(false);
    expect(importRefetchInterval(undefined)).toBe(false);
  });
});
