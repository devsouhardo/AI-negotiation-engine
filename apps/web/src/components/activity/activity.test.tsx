import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import type { components } from "@/api/types";

import { AuditTable, auditFilterFromSearch } from "./AuditTable";
import { RunsTable } from "./RunsTable";
import { ToolsMatrix, matrixState } from "./ToolsMatrix";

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
    expect(ok).toHaveTextContent("ok");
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
  });
});
