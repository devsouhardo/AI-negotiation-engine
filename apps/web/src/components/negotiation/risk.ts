import { formatNumber } from "@/lib/format";

/** Words for the reason codes of app/rules/risk.py; `limit` reads "your 12% limit". */
const REASON_WORDS: Record<string, (limit: string) => string> = {
  ordinary_price_delivery_or_terms_ask: (limit) => `an ordinary price ask inside ${limit}`,
  clarification_or_information_request: () => "a question with no price in it",
  concession_above_limit: (limit) => `the ask goes past ${limit}`,
  supplier_spend_above_threshold: () => "your spend with this supplier is above the high-spend line",
  supplier_spend_fx_unresolved: () => "some spend with this supplier has no exchange rate yet",
  contract_clause_cited: () => "the email cites a contract clause",
  strategic_supplier: () => "this is a strategic supplier",
  contract_change: () => "it changes a contract",
  volume_commitment: () => "it commits to a volume",
  prepayment_terms: () => "it offers prepayment",
  purchase_order_creation: () => "it creates a purchase order",
};

const WHO_DECIDES: Record<string, string> = {
  low: "a buyer or admin can approve",
  medium: "a buyer or admin can approve",
  high: "only an admin can approve",
  critical: "an admin must approve and policy cannot waive it",
};

/**
 * The risk tier explained in words, e.g. "medium risk: an ordinary price ask inside
 * your 12% limit, so a buyer or admin can approve". The tier and its reasons come
 * from the API (app/rules/risk.py); unknown codes are left out, never shown raw.
 */
export function riskSentence({
  tier,
  reasons,
  maxConcessionPct,
  auto = false,
}: {
  tier: string | null;
  reasons: readonly string[];
  maxConcessionPct: string | null;
  auto?: boolean;
}): string {
  const who = tier === null ? undefined : WHO_DECIDES[tier];
  if (tier === null || who === undefined) return "risk is scored when you submit for approval";
  const limit =
    maxConcessionPct === null ? "your concession limit" : `your ${formatNumber(maxConcessionPct)}% limit`;
  const words = reasons.flatMap((code) => {
    const word = REASON_WORDS[code];
    return word === undefined ? [] : [word(limit)];
  });
  const why = words.length === 0 ? "" : `: ${words.join(" and ")}`;
  return `${tier} risk${why}, so ${auto ? "policy approved it on its own" : who}`;
}
