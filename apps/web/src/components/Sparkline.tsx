import type { ReactElement } from "react";

export type SparklineValue = number | string;

function coordinate(value: number): string {
  return Number(value.toFixed(2)).toString();
}

/**
 * Scale values into the list's 56 by 16 box, 2px in from the top and bottom. A
 * presentation-only transform: the API stays the source of every price, and nothing
 * here averages or interpolates.
 */
export function sparklinePoints(values: readonly SparklineValue[]): string {
  const numbers = values.map(Number).filter(Number.isFinite);
  if (numbers.length === 0) return "";
  const minimum = Math.min(...numbers);
  const range = Math.max(...numbers) - minimum;
  const last = numbers.length - 1;
  return numbers
    .map((value, index) => {
      const x = last === 0 ? 28 : (index / last) * 56;
      const y = range === 0 ? 8 : 14 - ((value - minimum) / range) * 12;
      return `${coordinate(x)},${coordinate(y)}`;
    })
    .join(" ");
}

/** An item's monthly medians as a line, for the Items list's Trend column. */
export function Sparkline({
  values,
  label = "Monthly median price, trend",
}: {
  values: readonly SparklineValue[];
  label?: string;
}): ReactElement {
  const points = sparklinePoints(values);
  return (
    <svg aria-label={label} data-testid="sparkline" height="16" role="img" viewBox="0 0 56 16" width="56">
      <title>{label}</title>
      {points === "" ? null : <polyline fill="none" points={points} stroke="#8d8d8d" strokeWidth="1.4" />}
    </svg>
  );
}
