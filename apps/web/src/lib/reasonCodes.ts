/**
 * Sentences for the codes the API returns (policy violations, autonomy reasons,
 * normalization and baseline reasons, sources). Codes are machine identifiers;
 * the UI shows only these words, and an unmapped code gets a generic sentence.
 */
const REASONS: Record<string, string> = {
  // app/rules/autonomy.py
  invalid_level: "That autonomy level does not exist.",
  gates_not_passed: "Locked until the production gates pass.",
  level_4_not_in_release: "Not available in this release.",
  // app/rules/policy.py
  supplier_score_unknown: "The supplier has no score yet.",
  supplier_score_below_min: "The supplier score is below the policy minimum.",
  reference_price_missing: "There is no reference price to measure the ask against.",
  concession_exceeds_limit: "The ask exceeds the max price concession.",
  target_below_walk_away_logic: "The target is below the walk-away price.",
  terms_exceed_max: "The payment terms exceed the policy maximum.",
  volume_commitment_not_allowed: "Policy does not allow volume commitments.",
  contract_change_not_allowed: "Policy does not allow contract changes.",
  // app/rules/normalize.py
  freight_unknown_exw: "Freight is unknown on an ex-works quote.",
};

// app/rules/normalize.py and app/services/normalization.py: why a price is not comparable yet.
const UNRESOLVED: Record<string, string> = {
  pack_unconfirmed: "The pack size is not confirmed.",
  pack_unresolved: "The pack size is not confirmed.",
  tax_unknown: "It is unclear whether the price includes tax.",
  tax_unresolved: "It is unclear whether the price includes tax.",
  fx_unavailable: "There is no exchange rate for this currency.",
  quantity_missing_for_freight: "Freight needs an order quantity to spread over.",
  quantity_missing_for_discount: "The discount needs an order quantity to spread over.",
  discount_ambiguous: "Both a discount amount and a discount percent were given.",
  non_positive_price: "The price is zero or negative.",
  line_type_not_goods: "This line is a fee or service, not goods.",
};

// app/rules/baseline.py: why an item has no baseline price.
const BASELINE: Record<string, string> = {
  no_normalized_observation: "No comparable price yet.",
  outside_window: "The last comparable price is older than six months.",
  site_mismatch: "No comparable price for this site.",
};

// PriceObservation.source_type (app/models/price_observation.py).
const SOURCES: Record<string, string> = {
  invoice: "Invoice",
  po: "Purchase order",
  quote: "Quote",
  catalog: "Catalog",
  csv: "Spreadsheet",
};

// DocumentKind (app/models/document.py).
const DOCUMENT_KINDS: Record<string, string> = {
  quote: "Quote",
  invoice: "Invoice",
  contract: "Contract",
  po: "Purchase order",
  item_list: "Item list",
  email: "Email",
};

/** A sentence for a policy or autonomy ``code``. */
export function reasonText(code: string): string {
  return REASONS[code] ?? "Blocked by policy.";
}

/** Why a price observation cannot be compared yet. */
export function unresolvedText(code: string): string {
  return UNRESOLVED[code] ?? "Not comparable yet.";
}

/** Why an item has no baseline; ``null`` when the API gave no reason. */
export function baselineText(code: string | null): string {
  return (code === null ? undefined : BASELINE[code]) ?? "No baseline price yet.";
}

/** Where a price came from: invoice, quote, purchase order... */
export function sourceText(code: string): string {
  return SOURCES[code] ?? "Document";
}

/** A document kind as a word. */
export function documentKindText(code: string): string {
  return DOCUMENT_KINDS[code] ?? "Document";
}
