import type { ReactElement } from "react";

import type { components } from "@/api/types";
import { formatPrice } from "@/lib/format";

type Month = components["schemas"]["PriceHistoryMonth"];

// The plot sits in a fixed 520 by 150 box and scales down with its column.
const PLOT_WIDTH = 442;
const AXIS_Y = 128;
const BAR_HEIGHT = 105;
const MONTH = new Intl.DateTimeFormat("en-US", { month: "short", timeZone: "UTC" });

function monthLabel(month: string): string {
  return MONTH.format(new Date(`${month}T00:00:00Z`));
}

function round(value: number): string {
  return value.toFixed(1);
}

/**
 * The API's monthly median per unit as bars from zero, the latest in white, with the
 * baseline as a dashed line. Plotting only: every number shown is the API's, and the
 * bar heights are those numbers scaled to the box.
 */
export function PriceChart({
  months,
  baseline,
  unit,
}: {
  months: readonly Month[];
  baseline: string | null;
  unit: string;
}): ReactElement {
  const top = Math.max(...months.map((month) => Number(month.median)), baseline === null ? 0 : Number(baseline));
  const height = (value: string): number => (top > 0 ? (Number(value) / top) * BAR_HEIGHT : 0);
  const slot = PLOT_WIDTH / Math.max(months.length, 8);
  const bar = slot * 0.56;
  const label = `Monthly median per ${unit}: ${months
    .map((month) => `${monthLabel(month.month)} ${formatPrice(month.median)}`)
    .join(", ")}.${baseline === null ? "" : ` Baseline ${formatPrice(baseline)}.`}`;
  const baselineY = baseline === null ? null : AXIS_Y - height(baseline);

  return (
    <svg
      role="img"
      aria-label={label}
      data-testid="price-chart"
      viewBox="0 0 520 150"
      className="mt-2.5 block h-auto w-full max-w-[520px]"
    >
      <title>{label}</title>
      <line x1="0" x2={PLOT_WIDTH} y1={AXIS_Y} y2={AXIS_Y} stroke="#262626" />
      {months.map((month, index) => {
        const latest = index === months.length - 1;
        const h = height(month.median);
        const x = index * slot + (slot - bar) / 2;
        return (
          <g key={month.month}>
            <rect x={round(x)} y={round(AXIS_Y - h)} width={round(bar)} height={round(h)} rx="2" fill={latest ? "#fff" : "#5c5c5c"} />
            <text
              x={round(x + bar / 2)}
              y={round(AXIS_Y - h - 5)}
              textAnchor="middle"
              fontFamily="ui-monospace,Menlo,monospace"
              fontSize="9.5"
              fill={latest ? "#fff" : "#8a8a8a"}
            >
              {formatPrice(month.median)}
            </text>
            <text x={round(x + bar / 2)} y="144" textAnchor="middle" fontSize="10" fill="#6b6b6b">
              {monthLabel(month.month)}
            </text>
          </g>
        );
      })}
      {baseline === null || baselineY === null ? null : (
        <>
          <line x1="0" x2={PLOT_WIDTH + 4} y1={round(baselineY)} y2={round(baselineY)} stroke="#a3a3a3" strokeDasharray="3 3" />
          <text x={PLOT_WIDTH + 8} y={round(baselineY + 3)} fontSize="10" fill="#a3a3a3">
            baseline
          </text>
          <text x={PLOT_WIDTH + 8} y={round(baselineY + 15)} fontSize="10" fontFamily="ui-monospace,Menlo,monospace" fill="#a3a3a3">
            {formatPrice(baseline)}
          </text>
        </>
      )}
    </svg>
  );
}
