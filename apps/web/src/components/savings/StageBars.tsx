import type { ReactElement } from "react";

import type { components } from "@/api/types";
import { Skeleton } from "@/components/ui/states";
import { formatMoney } from "@/lib/format";

type SavingsSummary = components["schemas"]["SavingsSummary"];

export type StageBarsProps = {
  summary: SavingsSummary;
};

type Stage = {
  key: "identified" | "asked" | "agreed" | "realized";
  label: string;
  tone: string;
};

// Color means status only: the stages before realized are grays that brighten as a
// saving firms up, and only realized (done) is green.
const STAGES: ReadonlyArray<Stage> = [
  { key: "identified", label: "Identified", tone: "bg-dim" },
  { key: "asked", label: "Asked", tone: "bg-mut" },
  { key: "agreed", label: "Agreed", tone: "bg-fg" },
  { key: "realized", label: "Realized", tone: "bg-ok" },
];

function displayAmount(value: string | null): string {
  // null: no FX rate converts the stage into the base currency (#646).
  if (value === null) return "Unavailable";
  return formatMoney(value);
}

/**
 * Widths are presentation-only ratios. The API remains the only source for
 * every amount shown in this component, including the independent probable
 * value.
 */
export function stageWidth(
  value: string | null,
  identified: string | null,
): string {
  if (value === null || identified === null) return "0%";
  const base = Number(identified);
  if (!Number.isFinite(base) || base <= 0) return "0%";

  const width = (Number(value) / base) * 100;
  if (!Number.isFinite(width) || width <= 0) return "0%";
  return `${Math.min(width, 100).toFixed(2)}%`;
}

function StageBar({
  stage,
  value,
  identified,
  probable,
}: {
  stage: Stage;
  value: string | null;
  identified: string | null;
  probable: string | null;
}): ReactElement {
  const width =
    stage.key === "identified" ? "100%" : stageWidth(value, identified);

  return (
    <div
      data-testid={`savings-stage-${stage.key}`}
      className="grid grid-cols-[5.5rem_minmax(0,1fr)_6rem] items-center gap-3 text-xs"
    >
      <span>{stage.label}</span>
      <div className="relative h-4 overflow-visible bg-line">
        <div
          data-testid={`savings-stage-${stage.key}-bar`}
          className={`absolute inset-y-0 left-0 ${stage.tone}`}
          style={{ width }}
        />
        {stage.key === "identified" && (
          <div
            data-testid="savings-stage-probable-bar"
            role="img"
            aria-label="Probable identified savings"
            className="savings-probable absolute inset-y-0 left-full"
            style={{
              width: stageWidth(probable, identified),
              backgroundImage:
                "repeating-linear-gradient(135deg, rgba(255,255,255,.6) 0, rgba(255,255,255,.6) 1px, transparent 1px, transparent 5px)",
            }}
          />
        )}
      </div>
      <span className="text-right font-mono tabular-nums">
        {displayAmount(value)}
      </span>
    </div>
  );
}

export function StageBars({ summary }: StageBarsProps): ReactElement {
  return (
    <section aria-labelledby="savings-stages-heading">
      <h2 id="savings-stages-heading" className="mb-3 text-sm font-medium">
        Savings stages
      </h2>
      <div className="grid max-w-3xl gap-2 border border-line bg-sur p-4">
        {STAGES.map((stage) => (
          <StageBar
            key={stage.key}
            stage={stage}
            value={summary[stage.key]}
            identified={summary.identified}
            probable={summary.identified_probable}
          />
        ))}
        <div className="mt-1 grid grid-cols-[5.5rem_minmax(0,1fr)_6rem] gap-3 text-xs text-mut">
          <span>Probable</span>
          <div className="relative h-4" aria-hidden="true">
            <div
              className="absolute inset-y-0 left-0"
              style={{
                width: stageWidth(
                  summary.identified_probable,
                  summary.identified,
                ),
              }}
            />
          </div>
          <span className="text-right font-mono tabular-nums">
            {displayAmount(summary.identified_probable)}
          </span>
        </div>
      </div>
    </section>
  );
}

/** The stage panel's exact shape, labels included, while the figures load. */
export function StageBarsSkeleton(): ReactElement {
  return (
    <section aria-labelledby="savings-stages-heading">
      <h2 id="savings-stages-heading" className="mb-3 text-sm font-medium">
        Savings stages
      </h2>
      <div
        role="status"
        aria-label="Loading savings figures"
        className="grid max-w-3xl gap-2 border border-line bg-sur p-4"
      >
        {[...STAGES.map((stage) => stage.label), "Probable"].map((label) => (
          <div
            key={label}
            className="grid grid-cols-[5.5rem_minmax(0,1fr)_6rem] items-center gap-3 text-xs text-mut"
          >
            <span>{label}</span>
            <Skeleton className="h-4 w-full rounded-none" />
            <Skeleton className="ml-auto h-2.5 w-16" />
          </div>
        ))}
      </div>
    </section>
  );
}
