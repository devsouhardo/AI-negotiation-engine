import { Fragment } from "react";
import type { ReactElement } from "react";

import type { components } from "@/api/types";
import { Skeleton } from "@/components/ui/states";
import { formatMoney } from "@/lib/format";

type SavingsSummary = components["schemas"]["SavingsSummary"];
type StageKey = keyof SavingsSummary["counts"];

const STAGES: ReadonlyArray<{ key: StageKey; label: string; meaning: string }> = [
  { key: "identified", label: "Identified", meaning: "verified against your baseline" },
  { key: "asked", label: "Asked", meaning: "in asks you sent" },
  { key: "agreed", label: "Agreed", meaning: "confirmed in writing" },
  { key: "realized", label: "Realized", meaning: "seen on a later invoice" },
];

// Two by two below lg, four across with a › between each from lg up. The › cells are
// display:none below lg, so they take no grid cell there.
const GRID = "grid grid-cols-2 gap-1.5 lg:grid-cols-[1fr_14px_1fr_14px_1fr_14px_1fr] lg:gap-0";
const CARD = "min-w-0 rounded-[10px] border border-line px-3.5 py-3";

/**
 * Bar widths are presentation-only ratios to the identified figure. The API remains the
 * only source of every amount shown here.
 */
export function stageWidth(value: string | null, identified: string | null): string {
  if (value === null || identified === null) return "0%";
  const base = Number(identified);
  if (!Number.isFinite(base) || base <= 0) return "0%";
  const width = (Number(value) / base) * 100;
  if (!Number.isFinite(width) || width <= 0) return "0%";
  return `${Math.min(width, 100).toFixed(2)}%`;
}

function Arrow(): ReactElement {
  return (
    <span aria-hidden="true" className="hidden self-center text-center text-xs text-[#3a3a3a] lg:block">
      ›
    </span>
  );
}

/**
 * The four stages side by side, never merged or summed: each with its amount, how many
 * savings it sums and what it means. Realized is the only green. The line under them
 * names the currency and period and keeps probable savings out of every stage.
 */
export function Stages({ summary, caption }: { summary: SavingsSummary; caption: string }): ReactElement {
  return (
    <section aria-label="Savings stages">
      <div className={GRID}>
        {STAGES.map(({ key, label, meaning }, index) => {
          // null: no FX rate converts the stage into the base currency (#646).
          const value = summary[key];
          const count = summary.counts[key];
          const zero = value !== null && Number(value) === 0;
          const tone = value === null ? "text-mut" : zero ? "text-[#4a4a4a]" : key === "realized" ? "text-ok" : "";
          return (
            <Fragment key={key}>
              {index > 0 ? <Arrow /> : null}
              <div data-testid={`savings-stage-${key}`} className={CARD}>
                <p className="text-[11.5px] text-mut">{label}</p>
                <p
                  data-testid={`savings-stage-${key}-amount`}
                  title={summary.unavailable?.[key]}
                  className={`mt-1 font-mono text-[17px] font-semibold tracking-[-0.02em] sm:text-[22px] ${tone}`}
                >
                  {value === null ? "Unavailable" : formatMoney(value)}
                </p>
                <p className="mt-0.5 text-[11px] text-dim">
                  {count} {count === 1 ? "saving" : "savings"}
                  <span className="hidden sm:inline"> · {meaning}</span>
                </p>
                <div className="mt-2.5 hidden h-1 overflow-hidden rounded-full bg-[#1f1f1f] sm:block">
                  <div
                    data-testid={`savings-stage-${key}-bar`}
                    className={`h-full rounded-full ${key === "realized" ? "bg-ok" : "bg-[#8d8d8d]"}`}
                    style={{ width: stageWidth(value, summary.identified) }}
                  />
                </div>
              </div>
            </Fragment>
          );
        })}
      </div>
      <div className="mt-2 flex flex-wrap justify-between gap-x-4 gap-y-1 text-[11px]">
        <p className="text-dim">
          {summary.currency} a year · {caption}
          <span className="hidden sm:inline">
            {" "}
            · realized only once a later invoice or purchase order shows the agreed price
          </span>
        </p>
        <p className="text-mut">
          Probable, not counted: <span className="font-mono">{formatMoney(summary.identified_probable)}</span>
        </p>
      </div>
    </section>
  );
}

/** The four stage cards in their place while the figures load. */
export function StagesSkeleton(): ReactElement {
  return (
    <div role="status" aria-label="Loading savings figures" className={GRID}>
      {STAGES.map(({ key }, index) => (
        <Fragment key={key}>
          {index > 0 ? <Arrow /> : null}
          <div className={CARD}>
            <Skeleton className="h-2 w-1/2" />
            <Skeleton className="mt-3 h-4 w-3/4" />
            <Skeleton className="mt-3 h-1 w-full" />
          </div>
        </Fragment>
      ))}
    </div>
  );
}
