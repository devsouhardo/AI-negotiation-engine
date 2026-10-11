import type { ReactElement } from "react";

import type { components } from "@/api/types";
import { formatMoney, formatNumber } from "@/lib/format";

import { isZero } from "./words";

type Comparison = components["schemas"]["Comparison"];

/** The raw view's warning: what a naive tool would claim from the numbers as printed. */
export function TrapNote({
  comparison,
}: {
  comparison: Comparison;
}): ReactElement {
  const trapRow = comparison.rows.find((row) => !isZero(row.naive_saving));
  const ratio = trapRow?.naive_ratio;
  return (
    <p
      data-testid="trap-note"
      className="mt-4 animate-fade border-l-2 border-bad py-2 pl-3 text-xs text-bad"
    >
      Raw view: {trapRow?.supplier.name ?? "A quote"}{" "}
      {ratio == null
        ? "appears cheaper"
        : `looks ${formatNumber(ratio)}x cheaper`}{" "}
      on its quoted number and a naive tool would claim a{" "}
      {formatMoney(trapRow?.naive_saving ?? null, comparison.currency)} saving.
      This is the pack-size trap the comparison engine refuses to fall into.
      Unresolved pack sizes block comparison.
    </p>
  );
}
