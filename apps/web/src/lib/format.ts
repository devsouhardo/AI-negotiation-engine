/**
 * Format values that have already been calculated by the API (#620).
 *
 * Values stay Decimal strings at this boundary: the API rounds (app/rules/display.py)
 * and the browser only groups digits, drops or pads zeroes and adds suffixes. Nothing
 * here rounds, and nothing derives a price, delta, or saving from another value.
 */

const NOT_AVAILABLE = "not available";

function digits(value: string, minFraction: number): string {
  const negative = value.startsWith("-");
  const [integer = "0", fraction = ""] = (negative ? value.slice(1) : value).split(".");
  const kept = fraction.replace(/0+$/u, "").padEnd(minFraction, "0");
  const grouped = integer.replace(/\B(?=(\d{3})+(?!\d))/gu, ",");
  return `${negative ? "-" : ""}${grouped}${kept === "" ? "" : `.${kept}`}`;
}

function minorUnits(currency: string): number {
  try {
    return new Intl.NumberFormat("en-US", { style: "currency", currency }).resolvedOptions()
      .maximumFractionDigits ?? 2;
  } catch {
    return 2;
  }
}

/** `5,432.04 USD`: grouped, at the currency's minor unit; no currency, no suffix. */
export function formatMoney(value: string | null, currency?: string): string {
  if (value === null) return NOT_AVAILABLE;
  const shown = digits(value, currency === undefined ? 2 : minorUnits(currency));
  return currency === undefined ? shown : `${shown} ${currency}`;
}

/** `0.520`: a unit price at three places, the API's price scale. */
export function formatPrice(value: string | null): string {
  return value === null ? NOT_AVAILABLE : digits(value, 3);
}

/** `9,600`: a quantity or count without storage-scale zeroes. */
export function formatNumber(value: string | null): string {
  return value === null ? NOT_AVAILABLE : digits(value, 0);
}

/** `3%` for the ratio `0.03`: the decimal point moves two places, no arithmetic. */
export function formatPercent(ratio: string | null): string {
  if (ratio === null) return NOT_AVAILABLE;
  const negative = ratio.startsWith("-");
  const [integer = "0", fraction = ""] = (negative ? ratio.slice(1) : ratio).split(".");
  const padded = fraction.padEnd(2, "0");
  const whole = `${integer}${padded.slice(0, 2)}`.replace(/^0+(?=\d)/u, "");
  return `${formatNumber(`${negative ? "-" : ""}${whole}.${padded.slice(2)}`)}%`;
}
