import type { ReactElement } from "react";

import type { components } from "@/api/types";
import { formatPrice, formatSavings, formatThousands } from "@/lib/format";

type Comparison = components["schemas"]["Comparison"];

export function TrapNote({
  comparison,
  normalized,
}: {
  comparison: Comparison;
  normalized: boolean;
}): ReactElement {
  if (!normalized) {
    const trapRow = comparison.rows.find(
      (row) => row.naive_saving !== "0" && row.naive_saving !== "0.00",
    );
    return (
      <p
        data-testid="trap-note"
        className="border-l-2 border-bad py-2 pl-3 text-xs text-bad"
      >
        Raw view: {trapRow?.supplier.name ?? "A quote"} appears cheaper on its
        quoted number and a naive tool would claim a{" "}
        {formatSavings(trapRow?.naive_saving ?? null)} saving. This is the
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
        No comparable quote has a complete deterministic baseline yet.
      </p>
    );
  }

  return (
    <p
      data-testid="trap-note"
      className="border-l-2 border-ok py-2 pl-3 text-xs text-ok"
    >
      Best comparable landed price: {best.supplier.name} at{" "}
      {formatPrice(best.normalized.landed_unit_price)} /each,{" "}
      {best.delta_pct ?? "not available"}% below baseline. (
      {formatPrice(baseline.price)} -{" "}
      {formatPrice(best.normalized.landed_unit_price)}) x{" "}
      {formatThousands(comparison.annual_volume)} ={" "}
      {formatSavings(comparison.savings_per_year)} /yr. Deterministic; no model
      produced this number.
    </p>
  );
}
