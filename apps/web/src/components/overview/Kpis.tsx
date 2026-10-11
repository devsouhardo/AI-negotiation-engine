import type { ReactElement } from "react";

import type { components } from "@/api/types";
import { Skeleton } from "@/components/ui/states";
import { formatMoney } from "@/lib/format";

type SavingsSummary = components["schemas"]["SavingsSummary"];

// One-pixel gaps over the line color draw the dividers between cells.
const STRIP = "grid grid-cols-2 gap-px overflow-hidden rounded-lg border border-line bg-line lg:grid-cols-4";
const CELL = "bg-bg p-3";

/** The four savings stages, always all four, each its own figure: never summed across stages. */
export function Kpis({ summary }: { summary: SavingsSummary }): ReactElement {
  const perYear = `${summary.currency}/yr`;
  return (
    <div className={STRIP}>
      <Kpi
        label="Identified"
        value={summary.identified}
        reason={summary.unavailable?.identified}
        caption={
          summary.identified_probable === null ? (
            `${perYear}, verified + probable`
          ) : (
            <>
              {`${perYear}, `}
              <span data-testid="kpi-value-probable">{formatMoney(summary.identified_probable)}</span>
              {" probable"}
            </>
          )
        }
        testId="identified"
      />
      <Kpi
        label="Asked"
        value={summary.asked}
        reason={summary.unavailable?.asked}
        caption="in open negotiations"
        testId="asked"
      />
      <Kpi
        label="Agreed"
        value={summary.agreed}
        reason={summary.unavailable?.agreed}
        caption="confirmed in writing"
        testId="agreed"
      />
      <Kpi
        label="Realized"
        value={summary.realized}
        reason={summary.unavailable?.realized}
        caption="proven by later invoices"
        testId="realized"
      />
    </div>
  );
}

function Kpi({
  label,
  value,
  caption,
  testId,
  reason,
}: {
  label: string;
  value: string | null;
  reason?: string | undefined;
  caption: ReactElement | string;
  testId: string;
}): ReactElement {
  return (
    <div className={CELL}>
      <p className="text-[11px] text-mut">{label}</p>
      {value === null ? (
        <>
          <p data-testid={`kpi-value-${testId}`} title={reason} className="mt-1 text-lg text-bad">
            Unavailable
          </p>
          {reason ? <p className="text-[10px] text-mut">{reason}</p> : null}
        </>
      ) : (
        <p
          data-testid={`kpi-value-${testId}`}
          className={`mt-1 font-mono text-lg font-semibold tabular-nums ${testId === "realized" ? "text-ok" : "text-fg"}`}
        >
          {formatMoney(value)}
        </p>
      )}
      <p className="mt-0.5 text-[10px] text-dim">{caption}</p>
    </div>
  );
}

/** The strip's shape while the summary loads: four cells, a label and a figure each. */
export function KpisSkeleton(): ReactElement {
  return (
    <div role="status" aria-label="Loading savings" className={STRIP}>
      {["identified", "asked", "agreed", "realized"].map((key) => (
        <div key={key} className={CELL}>
          <Skeleton className="h-2.5 w-16" />
          <Skeleton className="mt-2.5 h-4 w-24" />
          <Skeleton className="mt-2 h-2 w-28" />
        </div>
      ))}
    </div>
  );
}
