import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { components } from "@/api/types";
import { withRouter } from "@/test/router";

const mocks = vi.hoisted(() => ({ GET: vi.fn(), POST: vi.fn() }));
vi.mock("@/lib/apiClient", () => ({ apiClient: mocks }));

import { ImportProgress, rejectedSentence } from "./ImportProgress";

type ImportRun = components["schemas"]["ImportRunRead"];
type ImportReport = components["schemas"]["ImportReport"];

const RUN: ImportRun = {
  id: "33333333-3333-7333-8333-333333333333",
  tenant_id: "11111111-1111-7111-8111-111111111111",
  document_id: "22222222-2222-7222-8222-222222222222",
  mapping_id: "44444444-4444-7444-8444-444444444444",
  job_id: "55555555-5555-7555-8555-555555555555",
  status: "queued",
  rows_total: 0,
  inserted: 0,
  updated: 0,
  skipped: 0,
  rejected: 0,
  started_at: null,
  finished_at: null,
  error: null,
};

function report(
  status: string,
  counts: Record<string, number>,
  byReason = {},
  template: ImportReport["template"] = "po",
): ImportReport {
  return {
    status,
    template,
    error: null,
    counts,
    by_reason: byReason,
    started_at: null,
    finished_at: null,
    duration_ms: null,
    sample_rejections: [],
  };
}

function renderProgress(run: ImportRun = RUN) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    withRouter(
      <QueryClientProvider client={queryClient}>
        <ImportProgress run={run} />
      </QueryClientProvider>,
    ),
  );
}

beforeEach(() => {
  mocks.GET.mockReset();
});

describe("import progress", () => {
  it("shows rows done of the file's total on a bar, with live counts, while the import runs", async () => {
    mocks.GET.mockResolvedValue({
      data: report("running", {
        rows: 1204,
        inserted: 612,
        updated: 22,
        skipped: 6,
        rejected: 0,
      }),
    });
    renderProgress();

    const status = await screen.findByText("Importing · 640 of 1,204 rows");
    expect(status.closest("[data-tone]")).toHaveAttribute("data-tone", "work");
    const bar = screen.getByRole("progressbar", { name: "Rows imported" });
    expect(bar).toHaveAttribute("aria-valuenow", "640");
    expect(bar).toHaveAttribute("aria-valuemax", "1204");
    expect(
      screen.getByText("612 new · 22 updated · 6 skipped · 0 rejected so far"),
    ).toBeInTheDocument();
  });

  it("ends with rows imported, rejected rows explained and downloadable", async () => {
    mocks.GET.mockResolvedValue({
      data: report(
        "done",
        { rows: 1204, inserted: 1180, updated: 12, skipped: 0, rejected: 12 },
        { "unit_price not numeric": 12 },
      ),
    });
    renderProgress();

    expect(await screen.findByText("1,192 rows imported")).toBeInTheDocument();
    expect(screen.getByText("· 12 rejected")).toBeInTheDocument();
    expect(
      screen.getByText(/Rejected rows had no usable unit price\./),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Download rejected rows" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "See new price history" }),
    ).toHaveAttribute("href", "/items");
  });

  it("offers no price history after an item list, which adds items, not prices", async () => {
    mocks.GET.mockResolvedValue({
      data: report(
        "done",
        { rows: 40, inserted: 40, updated: 0, skipped: 0, rejected: 0 },
        {},
        "item_master",
      ),
    });
    renderProgress();

    expect(await screen.findByText("40 rows imported")).toBeInTheDocument();
    expect(
      screen.queryByRole("link", { name: "See new price history" }),
    ).not.toBeInTheDocument();
  });

  it("says a file that would not parse failed, with no retry, even before the run list catches up", async () => {
    mocks.GET.mockResolvedValue({
      data: report("failed", { rows: 0, rejected: 0 }),
    });
    renderProgress();

    expect(await screen.findByText("Import failed")).toBeInTheDocument();
    expect(
      screen.getByText(/could not read this file as a table/),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Retry import" }),
    ).not.toBeInTheDocument();
  });

  it("says a dead import failed, why, and offers a retry", async () => {
    mocks.GET.mockResolvedValue({
      data: report("dead", { rows: 0, rejected: 0 }),
    });
    renderProgress();

    expect(await screen.findByText("Import failed")).toBeInTheDocument();
    expect(screen.getByText(/stopped before it finished/)).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Retry import" }),
    ).toBeInTheDocument();
  });

  it("counts each rejection reason when there are several", () => {
    expect(
      rejectedSentence({ "missing supplier_name": 2, "date unparseable": 1 }),
    ).toBe(
      "Rejected rows: 2 had no supplier name, 1 had a date APRON could not read.",
    );
  });
});
