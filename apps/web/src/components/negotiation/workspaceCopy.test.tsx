import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { ApiError } from "@/api/client";
import { formatPrice } from "@/lib/format";

import { FirewallTable } from "./FirewallTable";
import { TargetForm, targetFieldErrors } from "./TargetForm";
import { CounterFields, acceptedCopy } from "./ReplySummary";

describe("negotiation workspace copy (#644)", () => {
  it("labels the buyer's own target as your target, not ledger-verified", () => {
    render(
      <FirewallTable
        claims={[
          { text: "4.50", status: "ok", evidence_id: null, source_summary: null },
          {
            text: "4.86",
            status: "ok",
            evidence_id: "e1",
            source_summary: { quoted_price: "4.86" },
          },
        ]}
      />,
    );
    const rows = screen.getAllByRole("row");
    expect(rows[1]).toHaveTextContent("your target");
    expect(rows[1]).not.toHaveTextContent("verified");
    expect(rows[1]).not.toHaveTextContent("not available");
    expect(rows[2]).toHaveTextContent("verified");
  });

  it("formats source dates and field names in words instead of raw ISO strings and keys (#616)", () => {
    render(
      <FirewallTable
        timezone="Pacific/Auckland"
        claims={[
          {
            text: "4.86",
            status: "ok",
            evidence_id: "e1",
            source_summary: {
              quoted_price: "4.86",
              observed_at: "2026-08-27T00:00:00",
              received_at: "2026-10-06T11:30:00.400516+00:00",
            },
          },
        ]}
      />,
    );
    const row = screen.getAllByRole("row")[1];
    expect(row).toHaveTextContent("observed Aug 27, 2026");
    expect(row).toHaveTextContent("received Oct 7, 2026, 12:30 AM");
    expect(row).toHaveTextContent("quoted 4.860");
    expect(row).not.toHaveTextContent("_at");
    expect(row).not.toHaveTextContent("T00:00:00");
  });

  it("renders the parsed counter as labelled fields", () => {
    render(
      <CounterFields
        classification={{
          kind: "counter",
          source: "manual",
          terms_days: 30,
          counter_price: "4.620000",
        }}
      />,
    );
    expect(screen.getByText("Counter price")).toBeInTheDocument();
    expect(screen.getByText(formatPrice("4.620000"))).toBeInTheDocument();
    expect(screen.getByText("Payment terms")).toBeInTheDocument();
    expect(screen.getByText("30 days")).toBeInTheDocument();
    expect(document.body).not.toHaveTextContent("counter_price");
    expect(document.body).not.toHaveTextContent("kind counter");
  });

  it("says the buyer accepted the supplier's counter after a buyer accept", () => {
    expect(
      acceptedCopy(
        { kind: "counter", counter_price: "4.620000", written_confirmation: true },
        "4.620000",
      ),
    ).toBe(`You accepted the supplier's counter of ${formatPrice("4.620000")}.`);
    expect(acceptedCopy({ kind: "accept" }, "4.500000")).toBe(
      `Supplier accepted ${formatPrice("4.500000")} in writing.`,
    );
  });

  it("shows the API's field errors under the target inputs", () => {
    const error = new ApiError(
      422,
      "about:blank",
      "Validation error",
      undefined,
      undefined,
      [
        {
          loc: ["body", "target_price"],
          msg: "target must be below the baseline",
          type: "value_error",
        },
        {
          loc: ["body", "walk_away_price"],
          msg: "Input should be a valid decimal",
          type: "decimal_parsing",
        },
      ],
    );
    render(
      <TargetForm
        disabled={false}
        errors={targetFieldErrors(error)}
        onSubmit={vi.fn()}
      />,
    );
    expect(screen.getByLabelText("Target price")).toHaveAccessibleDescription(
      "target must be below the baseline",
    );
    expect(screen.getByLabelText("Walk-away price")).toHaveAccessibleDescription(
      "Input should be a valid decimal",
    );
  });
});
