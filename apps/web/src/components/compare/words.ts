import type { components } from "@/api/types";
import type { Tone } from "@/components/ui/status";
import { formatNumber, formatPercent, formatPrice } from "@/lib/format";

type Comparison = components["schemas"]["Comparison"];
type CompareRow = components["schemas"]["CompareRow"];
type CompareBaseline = components["schemas"]["CompareBaseline"];

/** Review kinds a buyer answers in Check that turn a blocked quote comparable. */
export type CheckKind = "pack_unresolved" | "tax_unresolved";

export type RowStatus = {
  key:
    | "best"
    | "current"
    | "comparable"
    | "unverified"
    | "pending"
    | "fixable"
    | "blocked";
  tone: Tone;
  label: string;
  note: string | null;
  /** The Check question that unblocks the row, when every reason is one a person answers there. */
  check: CheckKind | null;
};

/** Word a signed delta_pct ("-6.2" or "1.7") by its sign, never "-6.2% below" (#625). */
export function deltaWords(deltaPct: string | null): string {
  if (deltaPct === null) return "delta to baseline not available";
  return deltaPct.startsWith("-")
    ? `${deltaPct.slice(1)}% below baseline`
    : `${deltaPct}% above baseline`;
}

/** One block reason code from the API as a sentence; the code itself never reaches the screen. */
export function reasonWords(
  code: string,
  row: CompareRow,
  baseline: CompareBaseline | null,
): string {
  switch (code) {
    case "pack_unresolved":
      return `Pack size of "${row.raw.pack_name ?? row.raw.quoted_unit}" is not confirmed.`;
    case "tax_unresolved":
      return row.raw.tax_included === true
        ? "The price includes tax, but the rate is not stated."
        : "The quote does not say whether tax is included.";
    case "tier_incompatible":
      return row.raw.min_quantity !== null && baseline?.quantity != null
        ? `Price needs orders of ${formatNumber(row.raw.min_quantity)}+; yours are ${formatNumber(baseline.quantity)}.`
        : "The price is for a different order size than yours.";
    case "incoterm_material_difference":
      return "Delivery terms differ from your baseline and the freight cost is not stated.";
    case "site_mismatch":
      return "Quoted for a different site than your baseline.";
    case "ratio_unexplained":
      return "The price is too far from your baseline to be the same product and pack.";
    case "non_positive_price":
      return "The quoted price is zero or negative.";
    case "fx_unavailable":
      return `No ${row.raw.currency} exchange rate for the quote date yet.`;
    case "baseline_unavailable":
      return "There is no baseline price to compare against yet.";
    case "quantity_missing_for_freight":
      return "Freight is charged per order, but the order quantity is missing.";
    case "quantity_missing_for_discount":
      return "The discount is per order, but the order quantity is missing.";
    case "discount_ambiguous":
      return "The quote gives both a discount amount and a discount percentage.";
    default:
      return "One of this quote's inputs could not be verified.";
  }
}

const CHECK_KINDS: ReadonlySet<string> = new Set<CheckKind>([
  "pack_unresolved",
  "tax_unresolved",
]);

function isCheckKind(code: string): code is CheckKind {
  return CHECK_KINDS.has(code);
}

/** True when `row` is the API's `best` row (rows and best are separate objects). */
export function isBest(row: CompareRow, comparison: Comparison): boolean {
  const best = comparison.best;
  return (
    best !== null &&
    best.supplier.id === row.supplier.id &&
    best.quote_reference === row.quote_reference
  );
}

/** What one quote row means for the buyer: its status word, color and the sentence under it. */
export function rowStatus(row: CompareRow, comparison: Comparison): RowStatus {
  if (row.status === "pending") {
    return {
      key: "pending",
      tone: "work",
      label: "Working out the price",
      note: "APRON is still turning this quote into a landed price.",
      check: null,
    };
  }
  if (row.status === "blocked") {
    const note = row.blocked_reasons
      .map((code) => reasonWords(code, row, comparison.baseline))
      .join(" ");
    const checks = row.blocked_reasons.filter(isCheckKind);
    // Amber only when answering in Check is all it takes; any other reason keeps it out.
    if (
      checks[0] !== undefined &&
      checks.length === row.blocked_reasons.length
    ) {
      return {
        key: "fixable",
        tone: "need",
        label: "Can't compare yet",
        note,
        check: checks[0],
      };
    }
    return {
      key: "blocked",
      tone: "idle",
      label: "Not comparable",
      note,
      check: null,
    };
  }
  if (isBest(row, comparison)) {
    return {
      key: "best",
      tone: "ok",
      label: "Best switch",
      note: null,
      check: null,
    };
  }
  if (comparison.baseline?.supplier.id === row.supplier.id) {
    // _best leaves the baseline's own supplier out on purpose: re-quoting yourself is not a switch.
    const lower =
      row.delta_pct?.startsWith("-") === true && row.normalized !== null;
    return {
      key: "current",
      tone: "idle",
      label: "Current supplier",
      note: lower
        ? `Not a switch. Use it to ask ${row.supplier.name} to hold ${formatPrice(row.normalized?.landed_unit_price ?? null)}.`
        : "Not a switch.",
      check: null,
    };
  }
  if (row.confidence === "unverified") {
    return {
      key: "unverified",
      tone: "idle",
      label: "Not verified",
      note: "Its evidence is incomplete, so it cannot be the best switch.",
      check: null,
    };
  }
  return {
    key: "comparable",
    tone: "idle",
    label: "Comparable",
    note:
      row.delta_pct?.startsWith("-") === true
        ? null
        : "Lands at or above your baseline.",
    check: null,
  };
}

/** Where the baseline price came from, in words; a synthetic "po:<id>" reference is never shown. */
export function baselineSourceWords(baseline: CompareBaseline): string {
  const reference = baseline.source_reference.startsWith(
    `${baseline.source_type}:`,
  )
    ? ""
    : ` ${baseline.source_reference}`;
  const source =
    baseline.source_type === "invoice"
      ? `invoice${reference}`
      : baseline.source_type === "po"
        ? `purchase order${reference}`
        : baseline.source_type === "catalog"
          ? "catalog price"
          : baseline.source_type === "quote"
            ? "an earlier quote"
            : "an imported price list";
  return baseline.supplier.name === ""
    ? source
    : `${baseline.supplier.name} ${source}`;
}

/** Why there is no best switch, from best_reason and baseline_reason. */
export function noBestWords(comparison: Comparison, baseUnit: string): string {
  const baseline = comparison.baseline;
  if (baseline === null) {
    switch (comparison.baseline_reason) {
      case "outside_window":
        return "Your last price for this item is too old to use as a baseline, so no saving can be measured.";
      case "site_mismatch":
        return "Your last price for this item is from a different site, so no saving can be measured.";
      default:
        return "There is no baseline yet. A paid invoice, purchase order or catalog price for this item gives APRON one.";
    }
  }
  if (comparison.best_reason === "no_cheaper_comparable_quote") {
    return `No switch saves money: every comparable quote from another supplier lands at or above your baseline of ${formatPrice(baseline.price)}/${baseUnit}.`;
  }
  if (comparison.rows.length === 0) return "No quotes for this item yet.";
  return "No quote from another supplier can be compared yet. Each row says why.";
}

/**
 * The /review search that opens this item's Check question: a pack review links its item
 * (`/items/$id`), a tax review its comparison (`/compare?itemId=`). With no match, the queue itself.
 */
export function checkSearch(
  reviews: readonly components["schemas"]["ReviewItemOut"][],
  kind: CheckKind,
  itemId: string,
): { id?: string } {
  const review = reviews.find(
    (candidate) =>
      candidate.kind === kind &&
      (candidate.subject_link?.params["id"] === itemId ||
        candidate.subject_link?.search["itemId"] === itemId),
  );
  return review === undefined ? {} : { id: review.id };
}

export function isZero(value: string): boolean {
  return /^-?0(?:\.0+)?$/.test(value);
}

/**
 * How a quote became its landed price, one chip per step, every number the API's:
 * `0.550 / each incl 20% tax` → `0.458 / each ex tax` → `+0.030 freight (EXW)`.
 * The landed price itself is printed beside the bar, not repeated here.
 */
export function normalizationSteps(
  row: CompareRow,
  currency: string,
  baseUnit: string,
): string[] {
  const raw = row.raw;
  const normalized = row.normalized;
  const ccy = raw.currency === currency ? "" : ` ${raw.currency}`;
  const tax =
    raw.tax_included === null
      ? "tax not stated"
      : raw.tax_included
        ? `incl ${raw.tax_rate === null ? "" : `${formatPercent(raw.tax_rate)} `}tax`
        : "ex tax";
  const steps = [
    `${formatPrice(raw.quoted_price)}${ccy} / ${raw.quoted_unit} ${tax}`,
  ];
  if (normalized === null) return steps;
  // An each-priced, ex-tax quote in the comparison's currency has nothing to convert.
  const converted =
    raw.quoted_unit !== baseUnit || raw.tax_included !== false || ccy !== "";
  if (converted && normalized.unit_price_ex_tax !== null) {
    const fx =
      ccy !== "" && normalized.fx_rate !== null
        ? ` at ${formatNumber(normalized.fx_rate)}`
        : "";
    steps.push(
      `${formatPrice(normalized.unit_price_ex_tax)} / ${baseUnit} ex tax${fx}`,
    );
  }
  if (
    normalized.freight_per_unit !== null &&
    !isZero(normalized.freight_per_unit)
  ) {
    const terms = raw.incoterm === null ? "" : ` (${raw.incoterm})`;
    steps.push(`+${formatPrice(normalized.freight_per_unit)} freight${terms}`);
  }
  if (
    normalized.discount_per_unit !== null &&
    !isZero(normalized.discount_per_unit)
  ) {
    steps.push(`-${formatPrice(normalized.discount_per_unit)} discount`);
  }
  return steps;
}
