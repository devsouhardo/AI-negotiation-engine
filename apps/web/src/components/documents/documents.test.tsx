import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import type { ReactElement, ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { components } from "@/api/types";

const mocks = vi.hoisted(() => ({ GET: vi.fn() }));

vi.mock("@/lib/apiClient", () => ({ apiClient: mocks }));
vi.mock("@tanstack/react-router", () => ({
  Link: ({ to, children, ...rest }: { to: string; children: ReactNode }) => (
    <a href={to} {...rest}>
      {children}
    </a>
  ),
}));

import { DocumentsTable } from "./DocumentsTable";
import { ImportProgress } from "./ImportProgress";
import { StatusBadge } from "./StatusBadge";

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
    storage_key: "tenant/documents/quote.csv",
    filename: "quote.csv",
    display_name: "quote.csv",
    mime: "text/csv",
    size: 120,
    sha256: "a".repeat(64),
    source: "csv",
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

function importFixture(status: string = "done"): ImportRun {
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
    counts: { rows: 4, inserted: 2, updated: 0, skipped: 1, rejected },
    by_reason: rejected > 0 ? { bad_number: rejected } : {},
    started_at: "2026-09-14T00:00:00Z",
    finished_at: status === "done" ? "2026-09-14T00:01:00Z" : null,
    duration_ms: status === "done" ? 60_000 : null,
    sample_rejections: [],
  };
}

function renderWithQuery(ui: ReactElement) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={queryClient}>{ui}</QueryClientProvider>,
  );
}

describe("documents screen", () => {
  beforeEach(() => {
    mocks.GET.mockReset();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("status badge colours by status", () => {
    const { rerender } = render(<StatusBadge status="extracted" />);
    expect(screen.getByText("Extracted")).toHaveClass("text-ok");

    rerender(<StatusBadge status="review" />);
    expect(screen.getByText("Review")).toHaveClass("text-warn");

    rerender(<StatusBadge status="quarantined" />);
    expect(screen.getByText("Quarantined")).toHaveClass("text-bad");
  });

  it("rejected download only when rejected > 0", async () => {
    mocks.GET.mockResolvedValueOnce({ data: reportFixture("done", 2) });
    const firstView = renderWithQuery(<ImportProgress run={importFixture()} />);

    // A button, not a link: the file needs the bearer token a plain link cannot send.
    expect(
      await screen.findByRole("button", { name: /download rejected rows/i }),
    ).toBeInTheDocument();

    firstView.unmount();
    mocks.GET.mockReset();
    mocks.GET.mockResolvedValue({ data: reportFixture("done", 0) });
    renderWithQuery(<ImportProgress run={importFixture()} />);

    await waitFor(() => {
      expect(
        screen.queryByRole("button", { name: /download rejected rows/i }),
      ).not.toBeInTheDocument();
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

  it("injection badge shown when signals present", async () => {
    const document = documentFixture({
      meta: { injection_signals: ["role_marker"] },
    });
    mocks.GET.mockImplementation((path: string) => {
      if (path === "/documents") {
        return Promise.resolve({
          data: { items: [document], total: 1, limit: 50, offset: 0 },
        });
      }
      if (path === "/imports") return Promise.resolve({ data: [] });
      if (path === "/suppliers") {
        return Promise.resolve({
          data: { items: [], total: 0, limit: 200, offset: 0 },
        });
      }
      throw new Error(`Unexpected GET ${path}`);
    });

    renderWithQuery(<DocumentsTable search={{}} />);

    expect(
      await screen.findByText("Instruction-like content"),
    ).toBeInTheDocument();
    // The setup link opens the address and tiers screen, not the Google connector.
    expect(
      screen.getByRole("link", { name: "Email ingestion setup" }),
    ).toHaveAttribute("href", "/setup/email");
  });

  it("type column uses the filter's kind label", async () => {
    const document = documentFixture({ kind: "po" });
    mocks.GET.mockImplementation((path: string) => {
      if (path === "/documents") {
        return Promise.resolve({
          data: { items: [document], total: 1, limit: 50, offset: 0 },
        });
      }
      if (path === "/imports") return Promise.resolve({ data: [] });
      if (path === "/suppliers") {
        return Promise.resolve({
          data: { items: [], total: 0, limit: 200, offset: 0 },
        });
      }
      throw new Error(`Unexpected GET ${path}`);
    });

    renderWithQuery(<DocumentsTable search={{}} />);

    const table = await screen.findByRole("table");
    expect(
      await within(table).findByText("Purchase order"),
    ).toBeInTheDocument();
    expect(within(table).queryByText("Po")).toBeNull();
  });
  it("documents list polls while a row is in flight and slows to 30 s once rows are terminal", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    let current: Document = documentFixture({ status: "received" });
    mocks.GET.mockImplementation((path: string) => {
      if (path === "/documents") {
        return Promise.resolve({
          data: { items: [current], total: 1, limit: 50, offset: 0 },
        });
      }
      if (path === "/imports") return Promise.resolve({ data: [] });
      if (path === "/suppliers") {
        return Promise.resolve({
          data: { items: [], total: 0, limit: 200, offset: 0 },
        });
      }
      throw new Error(`Unexpected GET ${path}`);
    });
    const listCalls = (): number =>
      mocks.GET.mock.calls.filter(([path]) => path === "/documents").length;

    renderWithQuery(<DocumentsTable search={{}} />);
    await screen.findByRole("table");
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

  it("documents refetch interval follows row and stage state", async () => {
    const { documentsRefetchInterval } = await import("./DocumentsTable");
    expect(documentsRefetchInterval([])).toBe(30_000);
    expect(
      documentsRefetchInterval([documentFixture({ status: "received" })]),
    ).toBe(3000);
    expect(
      documentsRefetchInterval([documentFixture({ status: "parsed" })]),
    ).toBe(3000);
    expect(
      documentsRefetchInterval([documentFixture({ status: "classified" })]),
    ).toBe(3000);
    expect(
      documentsRefetchInterval([documentFixture({ status: "extracted" })]),
    ).toBe(30_000);
    expect(
      documentsRefetchInterval([documentFixture({ status: "quarantined" })]),
    ).toBe(30_000);
    expect(
      documentsRefetchInterval([
        documentFixture({
          status: "review",
          meta: { pipeline: { extract: { status: "running" } } },
        }),
      ]),
    ).toBe(3000);
  });
});
