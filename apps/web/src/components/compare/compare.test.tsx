import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import type { components } from "@/api/types";

import { CompareTable } from "./CompareTable";
import { InputsTable } from "./InputsTable";
import { TrapNote, deltaWords } from "./TrapNote";

type Comparison = components["schemas"]["Comparison"];
type CompareRow = components["schemas"]["CompareRow"];

const IDS = {
  apex: "11111111-1111-7111-8111-111111111111",
  meridian: "22222222-2222-7222-8222-222222222222",
  crestline: "33333333-3333-7333-8333-333333333333",
  delta: "44444444-4444-7444-8444-444444444444",
};

function supplier(id: string, name: string): CompareRow["supplier"] {
  return { id, name };
}

function rawQuote(
  quotedPrice: string,
  quotedUnit: string,
  overrides: Partial<CompareRow["raw"]> = {},
): CompareRow["raw"] {
  return {
    quoted_price: quotedPrice,
    quoted_unit: quotedUnit,
    currency: "USD",
    pack_name: null,
    pack_qty_claimed: null,
    tax_included: false,
    tax_rate: "0",
    incoterm: "DAP",
    freight_amount: "0",
    min_quantity: "1000",
    payment_terms: "Net 30",
    ...overrides,
  };
}

function row(
  values: Pick<
    CompareRow,
    "supplier" | "naive_number" | "naive_saving" | "status"
  > &
    Partial<Pick<CompareRow, "blocked_reasons" | "delta_pct" | "normalized">>,
): CompareRow {
  return {
    supplier: values.supplier,
    quote_reference: "SQ-2031-A",
    raw: rawQuote(values.naive_number, "each"),
    naive_number: values.naive_number,
    naive_saving: values.naive_saving,
    normalized:
      values.normalized === undefined
        ? {
            unit_price_ex_tax: "0.480",
            freight_per_unit: "0.000",
            discount_per_unit: null,
            landed_unit_price: "0.480",
            currency: "USD",
            fx_rate: "1",
            fx_rate_date: "2026-09-15",
          }
        : values.normalized,
    blocked_reasons: values.blocked_reasons ?? [],
    confidence: values.status === "comparable" ? "verified" : null,
    assumptions: [],
    delta_pct: values.delta_pct ?? "-7.7",
    status: values.status,
  };
}

const apex = row({
  supplier: supplier(IDS.apex, "Apex Packaging Co"),
  naive_number: "48.00",
  naive_saving: "0",
  status: "comparable",
  delta_pct: "-7.7",
  normalized: {
    unit_price_ex_tax: "0.480",
    freight_per_unit: "0.000",
    discount_per_unit: null,
    landed_unit_price: "0.480",
    currency: "USD",
    fx_rate: "1",
    fx_rate_date: "2026-09-15",
  },
});

const meridian = row({
  supplier: supplier(IDS.meridian, "Meridian Supplies"),
  naive_number: "0.55",
  naive_saving: "47450",
  status: "comparable",
  delta_pct: "-6.2",
  normalized: {
    unit_price_ex_tax: null,
    freight_per_unit: null,
    discount_per_unit: null,
    landed_unit_price: "0.488",
    currency: "USD",
    fx_rate: "1",
    fx_rate_date: "2026-09-15",
  },
});

const crestline = row({
  supplier: supplier(IDS.crestline, "Crestline Distribution"),
  naive_number: "470.00",
  naive_saving: "0",
  status: "blocked",
  blocked_reasons: ["pack_unresolved"],
  normalized: null,
  delta_pct: null,
});

const delta = row({
  supplier: supplier(IDS.delta, "Delta Gloves GmbH"),
  naive_number: "42.50",
  naive_saving: "0",
  status: "blocked",
  blocked_reasons: ["tier_incompatible"],
  normalized: null,
  delta_pct: null,
});

const comparison: Comparison = {
  baseline: {
    observation_id: "99999999-9999-7999-8999-999999999999",
    price: "0.520",
    currency: "USD",
    source_type: "invoice",
    source_reference: "INV-8812",
    supplier: apex.supplier,
    observed_at: "2026-07-14",
    quantity: "120000",
  },
  baseline_reason: null,
  rows: [apex, meridian, crestline, delta],
  best: meridian,
  best_reason: null,
  inputs: [
    {
      label: "unit / pack",
      cells: {
        "Apex Packaging Co": { value: "box", resolved: true },
        "Meridian Supplies": { value: "each", resolved: true },
        "Crestline Distribution": { value: "case", resolved: false },
        "Delta Gloves GmbH": { value: "box", resolved: true },
      },
    },
    {
      label: "quantity tier",
      cells: {
        "Apex Packaging Co": { value: "1000+", resolved: true },
        "Meridian Supplies": { value: "1000+", resolved: true },
        "Crestline Distribution": { value: "1000+", resolved: true },
        "Delta Gloves GmbH": { value: "50000+", resolved: false },
      },
    },
  ],
  annual_volume: "120000",
  currency: "USD",
  savings_per_year: "3840",
};

describe("quote comparison", () => {
  it("raw view shows naive number and naive saving in red", () => {
    render(
      <CompareTable
        baseUnit="each"
        comparison={comparison}
        normalized={false}
      />,
    );

    expect(
      screen.getByTestId("naive-number-Meridian Supplies"),
    ).toHaveTextContent("0.55");
    expect(
      screen.getByTestId("naive-saving-Meridian Supplies"),
    ).toHaveTextContent("47,450");
    expect(screen.getByTestId("naive-saving-Meridian Supplies")).toHaveClass(
      "text-bad",
    );
  });

  it("normalized view shows landed and delta and highlights best", () => {
    render(<CompareTable baseUnit="each" comparison={comparison} normalized />);

    expect(screen.getByTestId("best-row")).toHaveTextContent(
      "Meridian Supplies",
    );
    expect(screen.getByTestId("best-landed-price")).toHaveTextContent("0.488");
    expect(screen.getByTestId("best-landed-price")).toHaveClass("text-ok");
    expect(screen.getByTestId("delta-Meridian Supplies")).toHaveTextContent(
      "-6.2%",
    );
  });

  it("words the best delta by its sign", () => {
    expect(deltaWords("-6.2")).toBe("6.2% below baseline");
    expect(deltaWords("1.7")).toBe("1.7% above baseline");
  });

  it("says so when no comparable quote beats the baseline", () => {
    render(
      <TrapNote
        baseUnit="each"
        comparison={{
          ...comparison,
          best: null,
          best_reason: "no_cheaper_comparable_quote",
          savings_per_year: null,
        }}
        normalized
      />,
    );

    expect(screen.getByTestId("trap-note")).toHaveTextContent(
      "No comparable quote lands below the baseline",
    );
  });

  it("blocked rows span numeric columns with reasons", () => {
    const { rerender } = render(
      <CompareTable baseUnit="each" comparison={comparison} normalized />,
    );

    const numericCell = screen
      .getByTestId("blocked-row-Crestline Distribution")
      .querySelector("[data-testid=blocked-numeric-cell]");
    expect(numericCell).toHaveAttribute("colspan", "4");
    expect(numericCell).toHaveTextContent("not comparable");
    expect(
      screen.getByTestId("status-Crestline Distribution"),
    ).toHaveTextContent("pack_unresolved");

    rerender(
      <CompareTable
        baseUnit="each"
        comparison={comparison}
        normalized={false}
      />,
    );
    expect(
      screen
        .getByTestId("blocked-row-Crestline Distribution")
        .querySelector("[data-testid=blocked-numeric-cell]"),
    ).toHaveAttribute("colspan", "2");
  });

  it("inputs table cells green when resolved red when not", () => {
    render(<InputsTable inputs={comparison.inputs} />);

    expect(
      screen.getByTestId("input-cell-Apex Packaging Co-unit / pack"),
    ).toHaveClass("text-ok");
    expect(
      screen.getByTestId("input-cell-Crestline Distribution-unit / pack"),
    ).toHaveClass("text-bad");
  });

  it("renders API numbers without recomputation", () => {
    render(<CompareTable baseUnit="each" comparison={comparison} normalized />);

    expect(screen.getByTestId("best-landed-price")).toHaveTextContent(
      /^0\.488$/,
    );
  });

  it("raw trap note states the API's ratio", () => {
    render(
      <TrapNote
        baseUnit="each"
        comparison={{
          ...comparison,
          rows: [apex, { ...meridian, naive_ratio: "87" }, crestline, delta],
        }}
        normalized={false}
      />,
    );

    expect(screen.getByTestId("trap-note")).toHaveTextContent(
      "Raw view: Meridian Supplies looks 87x cheaper on its quoted number",
    );
  });

  it("raw trap note keeps its wording when the API has no ratio", () => {
    render(
      <TrapNote
        baseUnit="each"
        comparison={{
          ...comparison,
          rows: [apex, { ...meridian, naive_ratio: null }, crestline, delta],
        }}
        normalized={false}
      />,
    );

    const note = screen.getByTestId("trap-note");
    expect(note).toHaveTextContent(
      "Raw view: Meridian Supplies appears cheaper on its quoted number",
    );
    expect(note).not.toHaveTextContent(/\dx cheaper/);
  });
});
