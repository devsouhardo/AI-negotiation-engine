import type { ReactElement } from "react";

export type SparklineValue = number | string;

type Point = { x: number; y: number };

function coordinate(value: number): string {
  return Number(value.toFixed(2)).toString();
}

function finiteNumber(value: SparklineValue): number | undefined {
  const number = typeof value === "number" ? value : Number(value);
  return Number.isFinite(number) ? number : undefined;
}

/**
 * Scale values into the fixed 110 by 24 view box used by the compact tables.
 * This is deliberately a presentation-only transform: the API remains the
 * source of all price values and no values are averaged or interpolated here.
 */
export function sparklinePoints(values: readonly SparklineValue[]): string {
  const numericValues = values.flatMap((value) => {
    const number = finiteNumber(value);
    return number === undefined ? [] : [number];
  });
  if (numericValues.length === 0) return "";

  const minimum = Math.min(...numericValues);
  const maximum = Math.max(...numericValues);
  const range = maximum - minimum;
  const lastIndex = numericValues.length - 1;
  const points: Point[] = numericValues.map((value, index) => ({
    x: lastIndex === 0 ? 55 : (index / lastIndex) * 110,
    y: range === 0 ? 12 : 22 - ((value - minimum) / range) * 20,
  }));

  return points.map(({ x, y }) => `${coordinate(x)},${coordinate(y)}`).join(" ");
}

export type SparklineProps = {
  values: readonly SparklineValue[];
  label?: string;
};

export function Sparkline({
  values,
  label = "Price per unit, monthly trend",
}: SparklineProps): ReactElement {
  const points = sparklinePoints(values);
  return (
    <svg
      aria-label={label}
      data-testid="sparkline"
      height="24"
      role="img"
      viewBox="0 0 110 24"
      width="110"
      xmlns="http://www.w3.org/2000/svg"
    >
      <title>{label}</title>
      {points === "" ? null : (
        <polyline
          fill="none"
          points={points}
          stroke="currentColor"
          strokeWidth="2"
        />
      )}
    </svg>
  );
}
