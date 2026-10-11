import { act, fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { components } from "@/api/types";

import { auditQueryParams, runsQueryParams } from "@/routes/activity";

import { AuditTable, auditFilterFromSearch } from "./AuditTable";
import { FILTER_DEBOUNCE_MS } from "./DebouncedInput";
import { Pager } from "./Pager";
import { RunsTable } from "./RunsTable";
import { ToolsMatrix, matrixState } from "./ToolsMatrix";

// Components read the tenant timezone through a query; these render them bare.
vi.mock("@/lib/tenantTime", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/tenantTime")>()),
  useTenantTimezone: () => "UTC",
}));

type Run = components["schemas"]["RunOut"];
type ToolRule = components["schemas"]["ToolRuleOut"];
type AuditRow = components["schemas"]["AuditOut"];

const run = (overrides: Partial<Run>): Run => ({
  id: "run-1",
  kind: "extract_quote",
  model: "model",
  prompt_name: "extract_quote",
  prompt_version: "v1",
  status: "ok",
  reason: null,
  subject_type: "document",
  subject_id: "doc-1",
  subject_link: null,
  input_tokens: 100,
  output_tokens: 50,
  cost_usd: "0.012345",
  duration_ms: 420,
  request_id: "req-1",
  created_at: "2026-09-23T05:00:00Z",
  actions: [
    { id: "a1", tool: "pdf_parse", allowed: true, reason: null, created_at: "2026-09-23T05:00:00Z" },
    { id: "a2", tool: "create_po", allowed: false, reason: "tool_not_permitted", created_at: "2026-09-23T05:00:01Z" },
  ],
  ...overrides,
});

describe("activity screen", () => {
  it("blocked runs highlighted", () => {
    render(
      <RunsTable
        runs={[
          run({}),
          run({ id: "run-2", kind: "classify_document", status: "blocked", reason: "sender unverified: quarantined", actions: [] }),
        ]}
      />,
    );

    const blocked = screen.getByTestId("run-row-run-2");
    expect(blocked).toHaveTextContent("blocked");
    expect(blocked).toHaveTextContent("sender unverified: quarantined");
    expect(blocked).toHaveAttribute("data-status", "blocked");
    const ok = screen.getByTestId("run-row-run-1");
    expect(ok).toHaveTextContent("completed");
    expect(ok).toHaveTextContent("pdf_parse, create_po (denied)");
    expect(ok).toHaveTextContent("0.012345");
    expect(ok).toHaveTextContent("100 / 50");
  });

  it("matrix colours by agent_may_call", () => {
    const rules: ToolRule[] = [
      { tool: "pdf_parse", agent_may_call: true, requires: "" },
      { tool: "send_supplier_message", agent_may_call: true, requires: "control plane only: approval decided" },
      { tool: "create_po", agent_may_call: false, requires: "never: a human creates purchase orders" },
    ];
    expect(rules.map(matrixState)).toEqual(["yes", "via_control_plane", "never"]);

    render(<ToolsMatrix rules={rules} />);
    expect(screen.getByTestId("tool-row-pdf_parse")).toHaveTextContent("yes");
    expect(screen.getByTestId("tool-row-send_supplier_message")).toHaveTextContent("via control plane");
    expect(screen.getByTestId("tool-row-create_po")).toHaveTextContent("never");
    expect(screen.getByTestId("tool-row-create_po").querySelector("[data-state]")).toHaveAttribute("data-state", "never");
    // Rendered in the API's order, verbatim.
    const rows = screen.getAllByRole("row").slice(1);
    expect(rows.map((row) => row.getAttribute("data-testid"))).toEqual([
      "tool-row-pdf_parse",
      "tool-row-send_supplier_message",
      "tool-row-create_po",
    ]);
  });

  it("audit deep link filters from URL", () => {
    expect(auditFilterFromSearch({ tab: "audit", entity_type: "negotiation", entity_id: "neg-1" })).toEqual({
      entity_type: "negotiation",
      entity_id: "neg-1",
    });
    expect(auditFilterFromSearch({ tab: "audit" })).toEqual({});

    const rows: AuditRow[] = [
      {
        id: "audit-1",
        actor_type: "user",
        actor_id: "user-1",
        action: "negotiation.target_set",
        entity_type: "negotiation",
        entity_id: "neg-1",
        entity_name: "Apex Packaging Co, Corrugated box",
        entity_link: {
          route: "/negotiations/$id",
          params: { id: "neg-1" },
          search: {},
          href: "/negotiations/neg-1",
        },
        before: { target_price: null },
        after: { target_price: "0.455" },
        request_id: "req-1",
        job_id: null,
        created_at: "2026-09-23T05:00:00Z",
      },
    ];
    render(<AuditTable rows={rows} filter={{ entity_type: "negotiation", entity_id: "neg-1" }} onFilter={() => undefined} />);
    expect(screen.getByLabelText(/entity type/i)).toHaveValue("negotiation");
    expect(screen.getByLabelText(/entity id/i)).toHaveValue("neg-1");
    expect(screen.getByTestId("audit-row-audit-1")).toHaveTextContent("negotiation.target_set");
    expect(screen.getByTestId("audit-row-audit-1")).toHaveTextContent('"target_price": "0.455"');
    // #621: the entity reads as a linked name, not its id.
    expect(screen.getByRole("link", { name: "Apex Packaging Co, Corrugated box" })).toHaveAttribute(
      "href",
      "/negotiations/neg-1",
    );
  });

  it("partial entity id sends no request", () => {
    vi.useFakeTimers();
    try {
      const onFilter = vi.fn();
      render(<AuditTable rows={[]} filter={{}} onFilter={onFilter} />);
      const input = screen.getByLabelText(/entity id/i);
      for (const draft of ["5", "5d", "5d19f661"]) fireEvent.change(input, { target: { value: draft } });
      act(() => {
        vi.advanceTimersByTime(FILTER_DEBOUNCE_MS * 2);
      });
      expect(onFilter).not.toHaveBeenCalled();
      expect(screen.getByText(/enter the full id/i)).toBeInTheDocument();
      // A partial id in a URL is not sent either.
      expect(auditQueryParams({ entity_id: "5d19f661" })).toEqual({ limit: 50, offset: 0 });

      const id = "5d19f661-0000-7000-8000-000000000001";
      fireEvent.change(input, { target: { value: id } });
      expect(onFilter).not.toHaveBeenCalled();
      act(() => {
        vi.advanceTimersByTime(FILTER_DEBOUNCE_MS);
      });
      expect(onFilter).toHaveBeenCalledTimes(1);
      expect(onFilter).toHaveBeenCalledWith({ entity_id: id });
    } finally {
      vi.useRealTimers();
    }
  });

  it("debounces text filters to one commit", () => {
    vi.useFakeTimers();
    try {
      const onFilter = vi.fn();
      render(<AuditTable rows={[]} filter={{}} onFilter={onFilter} />);
      const input = screen.getByLabelText(/entity type/i);
      for (const draft of ["n", "ne", "neg"]) fireEvent.change(input, { target: { value: draft } });
      act(() => {
        vi.advanceTimersByTime(FILTER_DEBOUNCE_MS);
      });
      expect(onFilter).toHaveBeenCalledTimes(1);
      expect(onFilter).toHaveBeenCalledWith({ entity_type: "neg" });
    } finally {
      vi.useRealTimers();
    }
  });

  it("paging fetches offset 50", () => {
    const onOffset = vi.fn();
    const { rerender } = render(<Pager label="Audit" total={8609} offset={0} onOffset={onOffset} />);
    expect(screen.getByRole("navigation", { name: /audit pages/i })).toHaveTextContent("1 to 50 of 8,609");
    expect(screen.getByRole("button", { name: "Previous" })).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    expect(onOffset).toHaveBeenCalledWith(50);

    expect(auditQueryParams({ tab: "audit", audit_offset: 50 })).toEqual({ limit: 50, offset: 50 });
    expect(runsQueryParams({ run_kind: "dra", run_offset: 50 })).toEqual({ kind: "dra", limit: 50, offset: 50 });

    rerender(<Pager label="Audit" total={8609} offset={8600} onOffset={onOffset} />);
    expect(screen.getByRole("navigation", { name: /audit pages/i })).toHaveTextContent("8,601 to 8,609 of 8,609");
    expect(screen.getByRole("button", { name: "Next" })).toBeDisabled();
  });

  it("filtered empty state wording", () => {
    const { rerender } = render(<RunsTable runs={[]} filtered />);
    expect(screen.getByText("No runs match these filters.")).toBeInTheDocument();
    expect(screen.queryByText(/yet/)).toBeNull();
    rerender(<RunsTable runs={[]} />);
    expect(screen.getByText("No agent runs yet.")).toBeInTheDocument();
  });
});
