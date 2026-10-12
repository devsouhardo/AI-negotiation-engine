/**
 * Contract terms in words, from the structured values the API stores for each clause. Only
 * formatting: numbers are shown as stored (a cap ratio moves its decimal point), never derived.
 */
import type { components } from "@/api/types";
import { formatNumber, formatPercent } from "@/lib/format";
import { formatTenantDay } from "@/lib/tenantTime";

export type Contract = components["schemas"]["ContractOut"];
export type Constraint = components["schemas"]["ContractConstraintOut"];
type Kind = components["schemas"]["ConstraintKind"];

export const KIND_LABEL: Record<Kind, string> = {
  dates: "Dates",
  pricing: "Pricing",
  min_volume: "Minimum volume",
  payment_terms: "Payment terms",
  renewal: "Renewal",
  termination: "Termination",
  exclusivity: "Exclusivity",
  price_adjustment: "Price adjustment",
  confidentiality: "Confidentiality",
};

/** The short grid on a contract, in the mock's order. */
export const GRID: ReadonlyArray<{ kind: Kind; label: string }> = [
  { kind: "pricing", label: "Pricing" },
  { kind: "min_volume", label: "Minimum volume" },
  { kind: "payment_terms", label: "Payment" },
  { kind: "renewal", label: "Renewal" },
  { kind: "price_adjustment", label: "Price adjustment" },
  { kind: "confidentiality", label: "Confidentiality" },
];

const BASIS: Record<string, string> = {
  fixed_list: "Fixed list",
  quote_based: "Quote based",
  rate_card: "Rate card",
};

// JSON values arrive as strings (Decimals), numbers or booleans.
function text(value: unknown): string | null {
  if (typeof value === "string" && value.trim() !== "") return value;
  if (typeof value === "number") return value.toString();
  return null;
}

/** "Net 45", "Renews 12 months unless 60 days notice": one clause's stored value in words; null if the value says nothing readable. */
function valueWords(constraint: Constraint, supplierName: string): string | null {
  const value = constraint.value;
  switch (constraint.kind) {
    case "pricing":
      return BASIS[text(value.basis) ?? ""] ?? null;
    case "min_volume": {
      const amount = text(value.amount);
      const currency = text(value.currency);
      const period = text(value.period);
      return amount === null || currency === null
        ? null
        : `${formatNumber(amount)} ${currency}${period === null ? "" : ` a ${period}`}`;
    }
    case "payment_terms": {
      const net = text(value.net_days);
      if (net === null) return null;
      const discount = text(value.discount_pct);
      const days = text(value.discount_days);
      return discount === null || days === null
        ? `Net ${net}`
        : `Net ${net}, ${formatPercent(discount)} off if paid in ${days} days`;
    }
    case "renewal": {
      if (value.auto === false) return "Does not renew automatically";
      if (value.auto !== true) return null;
      const term = text(value.term_months);
      const notice = text(value.notice_days);
      return [
        term === null ? "Renews automatically" : `Renews ${term} months`,
        notice === null ? null : `unless ${notice} days notice`,
      ]
        .filter((part) => part !== null)
        .join(" ");
    }
    case "price_adjustment": {
      const index = text(value.index);
      const cap = text(value.cap_pct);
      const linked = index === null ? null : /\s/.test(index) ? `Linked to ${index}` : `${index}-linked`;
      if (linked === null) return cap === null ? null : `At most ${formatPercent(cap)} a year`;
      return cap === null ? linked : `${linked}, at most ${formatPercent(cap)}`;
    }
    case "confidentiality":
      if (value.pricing_confidential === true) return `Pricing confidential, so ${supplierName} is never cited`;
      return value.pricing_confidential === false ? "Pricing not confidential" : null;
    case "termination": {
      const notice = text(value.notice_days);
      if (notice === null) return null;
      return `${notice} days notice${value.for_convenience === true ? ", for convenience" : ""}`;
    }
    case "exclusivity":
      return value.exclusive === true ? "Exclusive" : value.exclusive === false ? "Not exclusive" : null;
    case "dates": {
      const from = text(value.effective_at);
      const to = text(value.expires_at);
      // Contract dates are calendar days: never shifted by a timezone.
      return from === null ? null : `${formatTenantDay(from, undefined)} to ${to === null ? "no end date" : formatTenantDay(to, undefined)}`;
    }
  }
}

/** A term for the grid: its stored value in words, else the clause as written. */
export function termSummary(constraint: Constraint, supplierName: string): string {
  return valueWords(constraint, supplierName) ?? constraint.clause_text;
}

/** Inside the 45-day expiry window of app/rules/contract_dates.py (EXPIRY_WINDOW_DAYS); the API sends no flag for it. */
export function expiringSoon(contract: Contract): boolean {
  const days = contract.days_to_expiry;
  return contract.expiry_status === "active" && days !== null && days >= 0 && days <= 45;
}

export function termsToReview(contract: Contract): number {
  return contract.constraints.filter((constraint) => constraint.needs_review).length;
}

/** Contract dates are calendar days: never shifted by a timezone. */
export function contractDay(value: string): string {
  return formatTenantDay(value, undefined);
}

/** "CON-11", or the API's label for a contract without a reference. */
export function contractName(contract: Contract): string {
  return contract.reference ?? contract.label;
}
