import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import type { components } from "@/api/types";
import { withRouter } from "@/test/router";

import { CompareTable } from "./CompareTable";
import { InputsTable } from "./InputsTable";
import { TrapNote } from "./TrapNote";
import {
  checkSearch,
  deltaWords,
  noBestWords,
  normalizationSteps,
  rowStatus,
} from "./words";

type Comparison = components["schemas"]["Comparison"];
type CompareRow = components["schemas"]["CompareRow"];
type ReviewItem = components["schemas"]["ReviewItemOut"];

const ITEM = "55555555-5555-7555-8555-555555555555";
const IDS = {
  apex: "11111111-1111-7111-8111-111111111111",
  meridian: "22222222-2222-7222-8222-222222222222",
  crestline: "33333333-3333-7333-8333-333333333333",
  delta: "44444444-4444-7444-8444-444444444444",
};

function rawQuote(
  quotedPrice: string,
  overrides: Partial<CompareRow["raw"]> = {},
): CompareRow["raw"] {
  return {
    quoted_price: quotedPrice,
    quoted_unit: "each",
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

function normalized(
  landed: string,
  overrides: Partial<NonNullable<CompareRow["normalized"]>> = {},
): CompareRow["normalized"] {
  return {
    unit_price_ex_tax: landed,
    freight_per_unit: "0.000",
    discount_per_unit: null,
    landed_unit_price: landed,
    currency: "USD",
    fx_rate: "1",
    fx_rate_date: "2026-09-15",
    ...overrides,
  };
}

function row(
  id: string,
  name: string,
  reference: string,
  values: Partial<CompareRow>,
): CompareRow {
  return {
    supplier: { id, name },
    quote_reference: reference,
    raw: rawQuote("1.00"),
    naive_number: "1.00",
    naive_saving: "0",
    normalized: null,
    blocked_reasons: [],
    confidence: "verified",
    assumptions: [],
    delta_pct: null,
    status: "comparable",
    ...values,
  };
}

const apex = row(IDS.apex, "Apex Packaging Co", "SQ-2031-A", {
  raw: rawQuote("48.00", { quoted_unit: "box", pack_qty_claimed: "100" }),
  naive_number: "48.00",
  normalized: normalized("0.480000"),
  delta_pct: "-7.7",
});

const meridian = row(IDS.meridian, "Meridian Supplies", "SQ-2031-B", {
  raw: rawQuote("0.55", {
    tax_included: true,
    tax_rate: "0.20",
    incoterm: "EXW",
  }),
  naive_number: "0.55",
  naive_saving: "47450",
  normalized: normalized("0.488", {
    unit_price_ex_tax: "0.458",
    freight_per_unit: "0.030",
  }),
  delta_pct: "-6.2",
});

const crestline = row(IDS.crestline, "Crestline Distribution", "SQ-2031-C", {
  raw: rawQuote("470.00", { quoted_unit: "case", pack_name: "case" }),
  naive_number: "470.00",
  status: "blocked",
  blocked_reasons: ["pack_unresolved"],
  confidence: "unverified",
});

const delta = row(IDS.delta, "Delta Gloves GmbH", "SQ-2031-D", {
  raw: rawQuote("42.50", { min_quantity: "50000", currency: "EUR" }),
  naive_number: "42.50",
  status: "blocked",
  blocked_reasons: ["tier_incompatible"],
  confidence: "unverified",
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
    quantity: "1000",
  },
  baseline_reason: null,
  rows: [meridian, apex, crestline, delta],
  best: { ...meridian },
  best_reason: null,
  inputs: [
    {
      label: "unit / pack",
      cells: {
        "Apex Packaging Co": { value: "box", resolved: true },
        "Crestline Distribution": { value: "case", resolved: false },
      },
    },
  ],
  annual_volume: "120000",
  currency: "USD",
  savings_per_year: "3840",
};

function review(kind: ReviewItem["kind"], itemId: string): ReviewItem {
  return {
    id: `review-${kind}`,
    kind,
    status: "open",
    reason: "Normalization requires review",
    subject_type: "item_pack",
    subject_id: "pack",
    subject_summary: null,
    subject_link: {
      href: `/items/${itemId}`,
      route: "/items/$id",
      params: { id: itemId },
      search: {},
    },
    audience: "buyer",
    payload: null,
    resolution: null,
    resolved_at: null,
    resolved_by: null,
    dedupe_key: "k",
    age_days: 0,
    names: {
      supplier_name: null,
      item_name: null,
      base_unit: null,
      sender_address: null,
      pack_name: null,
      proposed_units: null,
      quote_text: null,
      quote_reference: null,
    },
    tenant_id: "t",
    created_at: "2026-09-15T00:00:00Z",
    updated_at: "2026-09-15T00:00:00Z",
  };
}

function renderTable(normalizedView = true): void {
  render(
    withRouter(
      <CompareTable
        baseUnit="each"
        comparison={comparison}
        normalized={normalizedView}
        checkSearch={(kind) => ({ id: `q-${kind}` })}
      />,
    ),
  );
}

describe("row status", () => {
  it("the API's best row is the best switch", () => {
    expect(rowStatus(meridian, comparison)).toMatchObject({
      key: "best",
      tone: "ok",
      label: "Best switch",
    });
  });

  it("the current supplier is labelled, never a missed saving", () => {
    expect(rowStatus(apex, comparison)).toMatchObject({
      key: "current",
      tone: "idle",
      label: "Current supplier",
      note: "Not a switch. Use it to ask Apex Packaging Co to hold 0.480.",
    });
  });

  it("a pack the buyer can confirm is amber with its Check question", () => {
    expect(rowStatus(crestline, comparison)).toEqual({
      key: "fixable",
      tone: "need",
      label: "Can't compare yet",
      note: 'Pack size of "case" is not confirmed.',
      check: "pack_unresolved",
    });
  });

  it("a tier mismatch is not comparable, worded with both order sizes", () => {
    expect(rowStatus(delta, comparison)).toEqual({
      key: "blocked",
      tone: "idle",
      label: "Not comparable",
      note: "Price needs orders of 50,000+; yours are 1,000.",
      check: null,
    });
  });

  it("a pack question next to a tier mismatch is not offered as the fix", () => {
    const both = {
      ...crestline,
      blocked_reasons: ["pack_unresolved", "tier_incompatible"],
    };
    expect(rowStatus(both, comparison)).toMatchObject({
      key: "blocked",
      check: null,
    });
  });

  it("an unknown code reads as a sentence, never the code", () => {
    const odd = { ...delta, blocked_reasons: ["brand_new_code"] };
    expect(rowStatus(odd, comparison).note).toBe(
      "One of this quote's inputs could not be verified.",
    );
  });
});

describe("comparison words", () => {
  it("words the best delta by its sign", () => {
    expect(deltaWords("-6.2")).toBe("6.2% below baseline");
    expect(deltaWords("1.7")).toBe("1.7% above baseline");
  });

  it("says why there is no best switch", () => {
    expect(
      noBestWords(
        {
          ...comparison,
          best: null,
          best_reason: "no_cheaper_comparable_quote",
        },
        "each",
      ),
    ).toBe(
      "No switch saves money: every comparable quote from another supplier lands at or above your baseline of 0.520/each.",
    );
    expect(
      noBestWords(
        {
          ...comparison,
          baseline: null,
          baseline_reason: "outside_window",
          best: null,
        },
        "each",
      ),
    ).toMatch(/too old to use as a baseline/);
  });

  it("chains the normalization steps from API values only", () => {
    expect(normalizationSteps(meridian, "USD", "each")).toEqual([
      "0.550 / each incl 20% tax",
      "0.458 / each ex tax",
      "+0.030 freight (EXW)",
    ]);
    const plain = row(IDS.meridian, "Plain", "Q", {
      normalized: normalized("0.500"),
      raw: rawQuote("0.50"),
    });
    expect(normalizationSteps(plain, "USD", "each")).toEqual([
      "0.500 / each ex tax",
    ]);
  });

  it("links the open Check question for this item, else the queue", () => {
    const reviews = [
      review("item_match", ITEM),
      review("pack_unresolved", ITEM),
    ];
    expect(checkSearch(reviews, "pack_unresolved", ITEM)).toEqual({
      id: "review-pack_unresolved",
    });
    expect(checkSearch(reviews, "pack_unresolved", "another-item")).toEqual(
      {},
    );
  });
});

describe("quote comparison table", () => {
  it("normalized view: one row per quote with the API's landed price and delta", () => {
    renderTable();

    const best = screen.getByTestId("best-row");
    expect(best).toHaveTextContent("Meridian Supplies");
    expect(within(best).getByTestId("best-landed-price")).toHaveTextContent(
      /^0\.488$/,
    );
    expect(
      within(best).getByTestId("delta-Meridian Supplies"),
    ).toHaveTextContent("-6.2%");
    expect(
      within(best).getByRole("list", { name: /normalized/ }),
    ).toHaveTextContent(
      "0.550 / each incl 20% tax→0.458 / each ex tax→+0.030 freight (EXW)",
    );
    expect(screen.getByTestId("landed-Apex Packaging Co")).toHaveTextContent(
      /^0\.480$/,
    );
    expect(screen.getByTestId("status-Apex Packaging Co")).toHaveTextContent(
      "Current supplier",
    );
  });

  it("blocked rows say why in words and link the question that unblocks them", () => {
    renderTable();

    const crest = screen.getByTestId("blocked-row-Crestline Distribution");
    expect(crest).toHaveTextContent("Can't compare yet");
    expect(
      within(crest).getByRole("link", { name: "Answer in Check" }),
    ).toHaveAttribute("href", "/review?id=q-pack_unresolved");
    const deltaRow = screen.getByTestId("blocked-row-Delta Gloves GmbH");
    expect(deltaRow).toHaveTextContent("Not comparable");
    expect(within(deltaRow).queryByRole("link")).toBeNull();
    expect(screen.getByTestId("compare-table")).not.toHaveTextContent(
      /pack_unresolved|tier_incompatible/,
    );
  });

  it("raw view shows the naive number and the naive saving in red", () => {
    renderTable(false);

    expect(
      screen.getByTestId("naive-number-Meridian Supplies"),
    ).toHaveTextContent("0.550");
    expect(
      screen.getByTestId("naive-saving-Meridian Supplies"),
    ).toHaveTextContent("47,450");
    expect(screen.getByTestId("naive-saving-Meridian Supplies")).toHaveClass(
      "text-bad",
    );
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
});

describe("raw trap note", () => {
  it("states the API's ratio", () => {
    render(
      <TrapNote
        comparison={{
          ...comparison,
          rows: [apex, { ...meridian, naive_ratio: "87" }, crestline, delta],
        }}
      />,
    );

    expect(screen.getByTestId("trap-note")).toHaveTextContent(
      "Raw view: Meridian Supplies looks 87x cheaper on its quoted number",
    );
  });

  it("keeps its wording when the API has no ratio", () => {
    render(
      <TrapNote
        comparison={{
          ...comparison,
          rows: [apex, { ...meridian, naive_ratio: null }, crestline, delta],
        }}
      />,
    );

    const note = screen.getByTestId("trap-note");
    expect(note).toHaveTextContent(
      "Raw view: Meridian Supplies appears cheaper on its quoted number",
    );
    expect(note).not.toHaveTextContent(/\dx cheaper/);
  });
});
