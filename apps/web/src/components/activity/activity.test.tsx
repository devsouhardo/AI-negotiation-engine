import { act, fireEvent, render, screen, within } from "@testing-library/react";
import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";

import type { components } from "@/api/types";

import { auditQueryParams, runsQueryParams } from "@/routes/activity";

import { AuditTable, auditFilterFromSearch } from "./AuditTable";
import { FILTER_DEBOUNCE_MS } from "./DebouncedInput";
import { Pager } from "./Pager";
import { RunDetail, runSeconds } from "./RunDetail";
import { RunsList, type RunsListProps } from "./RunsList";
import { ToolsMatrix } from "./ToolsMatrix";
import { auditChange, jobLabel, mayState, toolLabel } from "./words";

// Components read the tenant timezone through a query; these render them bare.
vi.mock("@/lib/tenantTime", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/tenantTime")>()),
  useTenantTimezone: () => "UTC",
}));

// A router Link as a plain anchor whose href shows where it goes.
vi.mock("@tanstack/react-router", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@tanstack/react-router")>()),
  Link: ({
    to,
    params = {},
    search = {},
    children,
    className,
  }: {
    to: string;
    params?: Record<string, string>;
    search?: Record<string, string>;
    children: ReactNode;
    className?: string;
  }) => {
    const path = to.replace(/\$(\w+)/gu, (_, key: string) => params[key] ?? "");
    const query = new URLSearchParams(search).toString();
    return (
      <a href={query === "" ? path : `${path}?${query}`} className={className}>
        {children}
      </a>
    );
  },
}));

type Run = components["schemas"]["RunOut"];
type ToolRule = components["schemas"]["ToolRuleOut"];
type AuditRow = components["schemas"]["AuditOut"];

const DOC = "5d19f661-0000-7000-8000-000000000001";

const run = (overrides: Partial<Run>): Run => ({
  id: "run-1",
  kind: "extract_quote",
  model: "model",
  prompt_name: "extract_quote",
  prompt_version: "v1",
  status: "ok",
  reason: null,
  subject_type: "document",
  subject_id: DOC,
  subject_name: "Crestline price update, October",
  subject_source: "upload",
  subject_link: { route: "/documents", params: {}, search: { highlight: DOC }, href: `/documents?highlight=${DOC}` },
  input_tokens: 1600,
  output_tokens: 380,
  cost_usd: "0.008000",
  duration_ms: 1400,
  request_id: "req-1",
  created_at: "2026-10-12T10:12:02Z",
  actions: [],
  ...overrides,
});

const blocked = run({
  id: "run-2",
  kind: "classify_document",
  status: "blocked",
  reason: "sender unverified: visible From apexpack.example, header From apex-pack-billing.example. Quarantined",
  subject_name: "Invoice from Apex Packaging",
  subject_source: "email",
  actions: [
    { id: "a1", tool: "eml_unwrap", allowed: true, reason: null, created_at: "2026-10-12T10:12:02Z" },
    { id: "a2", tool: "send_supplier_message", allowed: false, reason: "tool_not_permitted", created_at: "2026-10-12T10:12:04Z" },
  ],
});

const rules: ToolRule[] = [
  { tool: "pdf_parse", agent_may_call: true, requires: "" },
  { tool: "extract_quote", agent_may_call: true, requires: "deterministic post-checks before any row is written" },
  { tool: "send_supplier_message", agent_may_call: true, requires: "control plane only: approval decided" },
  { tool: "create_po", agent_may_call: false, requires: "never: a human creates purchase orders" },
];

const page = (items: Run[], counts = { all: 6, ok: 3, blocked: 3, error: 0 }) => ({
  items,
  total: items.length,
  limit: 50,
  offset: 0,
  counts,
});

function renderList(props: Partial<RunsListProps>) {
  const handlers = { onStatus: vi.fn(), onKind: vi.fn(), onSelect: vi.fn(), onClearFilters: vi.fn(), onRetry: vi.fn() };
  render(
    <RunsList
      page={undefined}
      loading={false}
      error={null}
      status={undefined}
      kind={undefined}
      selected={undefined}
      totalRuns={6}
      timezone="UTC"
      now={Date.parse("2026-10-12T12:00:00Z")}
      {...handlers}
      {...props}
    />,
  );
  return handlers;
}

describe("plain words", () => {
  it("names jobs and tools in words and keeps a readable fallback for new codes", () => {
    expect(jobLabel("classify_document")).toBe("Identify a document");
    expect(jobLabel("draft_ask")).toBe("Draft an ask");
    expect(jobLabel("scan_opportunities")).toBe("Look for savings");
    expect(jobLabel("brand_new_job")).toBe("Brand new job");
    expect(toolLabel("eml_unwrap")).toBe("Unwrap an email");
    expect(rules.map(mayState)).toEqual(["yes", "yes", "after_approval", "never"]);
  });

  it("says what an audit row changed, without bookkeeping columns or raw ids", () => {
    expect(auditChange({ status: "pending" }, { status: "approved" })).toBe("status pending to approved");
    expect(
      auditChange(null, { id: DOC, tenant_id: DOC, target_price: "0.455", supplier_id: DOC, a: 1, b: 2 }),
    ).toBe("target price 0.455 · supplier id id · a 1 · 1 more");
    expect(auditChange({ note: "x" }, null)).toBe("note was x");
  });

  it("shows sub-second run times to a tenth", () => {
    expect([runSeconds(420), runSeconds(1400), runSeconds(0), runSeconds(61_000)]).toEqual([
      "0.4 s",
      "1.4 s",
      "0 s",
      "1:01",
    ]);
  });
});

describe("runs list", () => {
  it("lists each run as its job, subject, result and time, with counted result tabs", () => {
    const { onSelect } = renderList({
      page: page([run({}), { ...blocked, created_at: "2026-10-11T09:00:00Z" }]),
      selected: "run-2",
    });

    const completed = screen.getByTestId("run-row-run-1");
    expect(completed).toHaveTextContent("Read a quote");
    expect(completed).toHaveTextContent("Crestline price update, October");
    expect(completed).toHaveTextContent("Completed");
    expect(completed).toHaveTextContent("10:12");
    expect(completed).not.toHaveTextContent("extract_quote");
    const held = screen.getByTestId("run-row-run-2");
    expect(held).toHaveAttribute("data-status", "blocked");
    expect(held).toHaveTextContent("Identify a document");
    expect(held).toHaveTextContent("Blocked");
    // Not today: the day, not a clock time.
    expect(held).toHaveTextContent("Oct 11, 2026");
    expect(within(held).getByRole("button")).toHaveAttribute("aria-current", "true");

    expect(screen.getByRole("button", { name: "Blocked 3" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Failed 0" })).toBeInTheDocument();
    fireEvent.click(completed.querySelector("button") as HTMLButtonElement);
    expect(onSelect).toHaveBeenCalledWith("run-1");
  });

  it("filters by job by its code while showing words", () => {
    const { onKind, onStatus } = renderList({ page: page([run({})]) });
    const job = screen.getByLabelText("Job");
    expect(within(job).getByRole("option", { name: "Draft an ask" })).toHaveValue("draft_ask");
    fireEvent.change(job, { target: { value: "draft_ask" } });
    expect(onKind).toHaveBeenCalledWith("draft_ask");
    fireEvent.click(screen.getByRole("button", { name: "Failed 0" }));
    expect(onStatus).toHaveBeenCalledWith("error");
  });

  it("first day offers documents, a filtered empty says what is hidden", () => {
    renderList({ page: page([], { all: 0, ok: 0, blocked: 0, error: 0 }), totalRuns: 0 });
    expect(screen.getByText("No AI runs yet.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Add documents" })).toHaveAttribute("href", "/documents");
  });

  it("a filtered empty list says how many runs the filter hides and clears it", () => {
    const { onClearFilters } = renderList({ page: page([]), status: "error" });
    expect(screen.getByText("No run failed.")).toBeInTheDocument();
    expect(screen.getByText("6 runs are hidden by this filter.")).toBeInTheDocument();
    expect(screen.queryByText(/yet/)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Clear filters" }));
    expect(onClearFilters).toHaveBeenCalledTimes(1);
  });

  it("a failed refresh keeps the rows under the red line", () => {
    const { onRetry } = renderList({
      page: page([run({})]),
      error: "Couldn't refresh runs: no answer from the server. Showing what loaded at 10:14.",
    });
    expect(screen.getByRole("alert")).toHaveTextContent("Showing what loaded at 10:14.");
    expect(screen.getByTestId("run-row-run-1")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(onRetry).toHaveBeenCalledTimes(1);
  });

  it("loading holds the list's shape", () => {
    renderList({ loading: true });
    expect(screen.getByRole("status", { name: "Loading runs" })).toBeInTheDocument();
  });
});

describe("run detail", () => {
  it("a blocked run says which check held it and why, with the button a person needs", () => {
    render(<RunDetail run={blocked} rules={rules} timezone="UTC" />);

    expect(screen.getByRole("heading", { name: "Identify a document" })).toBeInTheDocument();
    expect(screen.getByText("Invoice from Apex Packaging · arrived by email")).toBeInTheDocument();
    const note = screen.getByRole("note");
    expect(note).toHaveTextContent("Blocked by a safety check.");
    expect(note).toHaveTextContent("apex-pack-billing.example");
    expect(within(note).getByRole("link", { name: "Review sender" })).toHaveAttribute(
      "href",
      `/documents?highlight=${DOC}`,
    );

    const steps = within(screen.getByRole("list", { name: "Steps" })).getAllByRole("listitem");
    expect(steps.map((step) => step.getAttribute("data-mark"))).toEqual(["done", "done", "held", "held"]);
    expect(steps[0]).toHaveTextContent("Asked the AI to identify a document");
    expect(steps[0]).toHaveTextContent("1,600 tokens in, 380 out · 0.008 USD");
    expect(steps[0]).toHaveTextContent("10:12:02");
    expect(steps[0]).toHaveTextContent("1.4 s");
    expect(steps[1]).toHaveTextContent("Unwrap an email");
    expect(steps[2]).toHaveTextContent("Send to a supplier");
    expect(steps[2]).toHaveTextContent("refused: not something the AI may do");
    expect(steps[3]).toHaveTextContent("Checked the sender");
    // Plain names only: no tool or job codes on screen.
    expect(screen.getByTestId("run-detail")).not.toHaveTextContent(/eml_unwrap|send_supplier_message|classify_document/);

    expect(screen.getByText("1.4 s in all · 0.008 USD")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "These steps in the audit log" })).toHaveAttribute(
      "href",
      `/activity?tab=audit&entity_type=document&entity_id=${DOC}`,
    );
    expect(
      screen.getByText(
        "It asked to unwrap an email and send to a supplier. It can send to a supplier only after a person approves. It can never create a purchase order.",
      ),
    ).toBeInTheDocument();
  });

  it("a completed run has no warning and says when the cost is not known", () => {
    render(<RunDetail run={run({ cost_usd: null })} rules={undefined} timezone="UTC" />);
    expect(screen.queryByRole("note")).toBeNull();
    expect(screen.getByText("1.4 s in all · cost not known")).toBeInTheDocument();
    expect(screen.getByText("Crestline price update, October · uploaded")).toBeInTheDocument();
  });
});

describe("what the AI may do", () => {
  it("is a plain table of actions with who checks each, no tool codes", () => {
    render(<ToolsMatrix rules={rules} />);
    expect(screen.getByTestId("tool-row-pdf_parse")).toHaveTextContent("Read a PDFyes");
    expect(screen.getByTestId("tool-row-send_supplier_message")).toHaveTextContent("after approval");
    expect(screen.getByTestId("tool-row-send_supplier_message")).toHaveTextContent("APRON never sends");
    expect(screen.getByTestId("tool-row-create_po")).toHaveTextContent("Create a purchase ordernevera person does it");
    expect(screen.getByRole("table")).not.toHaveTextContent(/pdf_parse|create_po|control plane/);
  });
});

describe("audit log", () => {
  const row: AuditRow = {
    id: "audit-1",
    actor_type: "user",
    actor_id: "user-1",
    actor_name: "Lena Fischer",
    action: "negotiation.target_set",
    entity_type: "negotiation",
    entity_id: "neg-1",
    entity_name: "Apex Packaging Co, Corrugated box",
    entity_link: { route: "/negotiations/$id", params: { id: "neg-1" }, search: {}, href: "/negotiations/neg-1" },
    before: { target_price: null },
    after: { target_price: "0.455" },
    request_id: "req-1",
    job_id: null,
    created_at: "2026-09-23T05:00:00Z",
  };

  it("reads who did what and what changed, linking the record, with the code kept on the row", () => {
    expect(auditFilterFromSearch({ tab: "audit", entity_type: "negotiation", entity_id: "neg-1" })).toEqual({
      entity_type: "negotiation",
      entity_id: "neg-1",
    });
    render(
      <AuditTable
        rows={[row, { ...row, id: "audit-2", actor_type: "system", actor_id: null, actor_name: null, action: "document.quarantined" }]}
        filter={{ entity_type: "negotiation", entity_id: "neg-1" }}
        onFilter={() => undefined}
      />,
    );
    expect(screen.getByLabelText("Record")).toHaveValue("negotiation");
    expect(screen.getByLabelText(/find a record/i)).toHaveValue("neg-1");
    const first = screen.getByTestId("audit-row-audit-1");
    expect(first).toHaveAttribute("data-action", "negotiation.target_set");
    expect(first).toHaveTextContent("Lena Fischer");
    expect(first).toHaveTextContent("Negotiation target set");
    expect(first).toHaveTextContent("target price null to 0.455");
    expect(within(first).getByRole("link", { name: "Apex Packaging Co, Corrugated box" })).toHaveAttribute(
      "href",
      "/negotiations/neg-1",
    );
    expect(screen.getByTestId("audit-row-audit-2")).toHaveTextContent("APRONHeld a document");
  });

  it("a partial id sends no request", () => {
    vi.useFakeTimers();
    try {
      const onFilter = vi.fn();
      render(<AuditTable rows={[]} filter={{}} onFilter={onFilter} />);
      const input = screen.getByLabelText(/find a record/i);
      for (const draft of ["5", "5d", "5d19f661"]) fireEvent.change(input, { target: { value: draft } });
      act(() => {
        vi.advanceTimersByTime(FILTER_DEBOUNCE_MS * 2);
      });
      expect(onFilter).not.toHaveBeenCalled();
      expect(screen.getByText(/enter the full id/i)).toBeInTheDocument();
      // A partial id in a URL is not sent either.
      expect(auditQueryParams({ entity_id: "5d19f661" })).toEqual({ limit: 50, offset: 0 });

      fireEvent.change(input, { target: { value: DOC } });
      act(() => {
        vi.advanceTimersByTime(FILTER_DEBOUNCE_MS);
      });
      expect(onFilter).toHaveBeenCalledTimes(1);
      expect(onFilter).toHaveBeenCalledWith({ entity_id: DOC });
    } finally {
      vi.useRealTimers();
    }
  });

  it("filters by record type at once and clears from the empty state", () => {
    const onFilter = vi.fn();
    render(<AuditTable rows={[]} filter={{ entity_type: "supplier" }} onFilter={onFilter} />);
    fireEvent.change(screen.getByLabelText("Record"), { target: { value: "document" } });
    expect(onFilter).toHaveBeenCalledWith({ entity_type: "document" });
    fireEvent.click(screen.getByRole("button", { name: "Clear filters" }));
    expect(onFilter).toHaveBeenLastCalledWith({});
  });
});

describe("paging", () => {
  it("fetches the next 50 and shows the range", () => {
    const onOffset = vi.fn();
    const { rerender } = render(<Pager label="Audit" total={8609} offset={0} onOffset={onOffset} />);
    expect(screen.getByRole("navigation", { name: /audit pages/i })).toHaveTextContent("1 to 50 of 8,609");
    expect(screen.getByRole("button", { name: "Previous" })).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    expect(onOffset).toHaveBeenCalledWith(50);

    expect(auditQueryParams({ tab: "audit", audit_offset: 50 })).toEqual({ limit: 50, offset: 50 });
    expect(runsQueryParams({ run_kind: "draft_ask", run_status: "blocked", run_offset: 50 })).toEqual({
      kind: "draft_ask",
      status: "blocked",
      limit: 50,
      offset: 50,
    });

    rerender(<Pager label="Audit" total={8609} offset={8600} onOffset={onOffset} />);
    expect(screen.getByRole("navigation", { name: /audit pages/i })).toHaveTextContent("8,601 to 8,609 of 8,609");
    expect(screen.getByRole("button", { name: "Next" })).toBeDisabled();
  });
});
