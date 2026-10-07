import type { ReactElement } from "react";

import type { components } from "@/api/types";
import { formatMoney } from "@/lib/format";

type SavingsSummary = components["schemas"]["SavingsSummary"];

export function Kpis({ summary }: { summary: SavingsSummary }): ReactElement {
  return (
    <section
      aria-label="Savings KPIs"
      className="grid grid-cols-2 gap-px border border-line bg-line lg:grid-cols-4"
    >
      <Kpi
        label="Identified"
        value={summary.identified}
        reason={summary.unavailable?.identified}
        currency={summary.currency}
        caption="verified + probable, /yr"
        testId="identified"
        probable={summary.identified_probable}
      />
      <Kpi
        label="Asked"
        value={summary.asked}
        reason={summary.unavailable?.asked}
        currency={summary.currency}
        caption="in active negotiations"
        testId="asked"
      />
      <Kpi
        label="Agreed"
        value={summary.agreed}
        reason={summary.unavailable?.agreed}
        currency={summary.currency}
        caption="supplier confirmed in writing"
        testId="agreed"
      />
      <Kpi
        label="Realized"
        value={summary.realized}
        reason={summary.unavailable?.realized}
        currency={summary.currency}
        caption="proven by later invoices"
        testId="realized"
      />
    </section>
  );
}

function Kpi({
  label,
  value,
  currency,
  caption,
  testId,
  probable,
  reason,
}: {
  label: string;
  value: string | null;
  reason?: string | undefined;
  currency: string;
  caption: string;
  testId: string;
  probable?: string | null;
}): ReactElement {
  return (
    <div className="min-h-28 bg-sur p-3">
      <p className="text-[11px] text-mut">{label}</p>
      <p
        className={`mt-1 font-mono text-lg tabular-nums ${testId === "realized" ? "text-ok" : "text-fg"}`}
      >
        {value === null ? (
          <span
            data-testid={`kpi-value-${testId}`}
            title={reason}
            className="text-warn"
          >
            Unavailable
          </span>
        ) : (
          <>
            <span data-testid={`kpi-value-${testId}`}>
              {formatMoney(value)}
            </span>
            <span className="ml-1 text-[10px] text-mut">{currency} /yr</span>
          </>
        )}
      </p>
      {probable !== undefined ? (
        <p className="mt-1 text-[10px] text-mut">
          Probable{" "}
          {probable === null ? (
            <span data-testid="kpi-value-probable">unavailable</span>
          ) : (
            <>
              <span data-testid="kpi-value-probable">
                {formatMoney(probable)}
              </span>{" "}
              {currency} /yr
            </>
          )}
        </p>
      ) : null}
      {value === null && reason ? (
        <p className="mt-1 text-[10px] text-warn">{reason}</p>
      ) : null}
      <p className="mt-2 text-[10px] text-dim">{caption}</p>
    </div>
  );
}
