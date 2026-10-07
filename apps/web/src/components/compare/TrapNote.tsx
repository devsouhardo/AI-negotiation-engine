import type { ReactElement } from "react";

import type { components } from "@/api/types";
import { formatMoney, formatNumber, formatPrice } from "@/lib/format";

type Comparison = components["schemas"]["Comparison"];

/** Word a signed delta_pct ("-6.2" or "1.7") by its sign, never "-6.2% below" (#625). */
export function deltaWords(deltaPct: string | null): string {
  if (deltaPct === null) return "delta to baseline not available";
  return deltaPct.startsWith("-")
    ? `${deltaPct.slice(1)}% below baseline`
    : `${deltaPct}% above baseline`;
}

export function TrapNote({
  comparison,
  normalized,
  baseUnit,
}: {
  comparison: Comparison;
  normalized: boolean;
  baseUnit: string;
}): ReactElement {
  if (!normalized) {
    const trapRow = comparison.rows.find(
      (row) => row.naive_saving !== "0" && row.naive_saving !== "0.00",
    );
    const ratio = trapRow?.naive_ratio;
    return (
      <p
        data-testid="trap-note"
        className="border-l-2 border-bad py-2 pl-3 text-xs text-bad"
      >
        Raw view: {trapRow?.supplier.name ?? "A quote"}{" "}
        {ratio == null
          ? "appears cheaper"
          : `looks ${formatNumber(ratio)}x cheaper`}{" "}
        on its quoted number and a naive tool would claim a{" "}
        {formatMoney(trapRow?.naive_saving ?? null, comparison.currency)} saving. This is the
        pack-size trap the comparison engine refuses to fall into. Unresolved
        pack relationships block comparison.
      </p>
    );
  }

  const best = comparison.best;
  const baseline = comparison.baseline;
  if (best === null || best.normalized === null || baseline === null) {
    return (
      <p
        data-testid="trap-note"
        className="border-l-2 border-line py-2 pl-3 text-xs text-mut"
      >
        {comparison.best_reason === "no_cheaper_comparable_quote"
          ? "No comparable quote lands below the baseline, so there is no saving."
          : "No comparable quote has a complete deterministic baseline yet."}
      </p>
    );
  }

  return (
    <p
      data-testid="trap-note"
      className="border-l-2 border-ok py-2 pl-3 text-xs text-ok"
    >
      Best comparable landed price: {best.supplier.name} at{" "}
      {formatPrice(best.normalized.landed_unit_price)} /{baseUnit},{" "}
      {deltaWords(best.delta_pct)}. ({formatPrice(baseline.price)} -{" "}
      {formatPrice(best.normalized.landed_unit_price)}) x{" "}
      {formatNumber(comparison.annual_volume)} ={" "}
      {formatMoney(comparison.savings_per_year, comparison.currency)} /yr. Deterministic; no model
      produced this number.
    </p>
  );
}
