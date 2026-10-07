/**
 * Format values that have already been calculated by the API.
 *
 * Comparison values are deliberately kept as strings at this boundary. The
 * browser may add separators or trailing zeroes for display, but never derives
 * a price, delta, or saving from another value.
 */

export function formatPrice(value: string | null): string {
  if (value === null) return "not available";
  const separator = value.indexOf(".");
  if (separator === -1) return `${value}.000`;
  const fraction = value.slice(separator + 1);
  if (fraction.length >= 3) return value;
  return `${value}${"0".repeat(3 - fraction.length)}`;
}

export const formatUnitPrice = formatPrice;

export function formatThousands(value: string | null): string {
  if (value === null) return "not available";
  const negative = value.startsWith("-");
  const unsigned = negative ? value.slice(1) : value;
  const separator = unsigned.indexOf(".");
  const integer = separator === -1 ? unsigned : unsigned.slice(0, separator);
  const fraction = separator === -1 ? "" : unsigned.slice(separator + 1);
  const grouped = integer.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  return `${negative ? "-" : ""}${grouped}${fraction === "" ? "" : `.${fraction}`}`;
}

export const formatSavings = formatThousands;

/** A stored quantity such as "1000.000000" as "1,000"; trims zeros, no arithmetic. */
export function formatQuantity(value: string): string {
  return formatThousands(
    value.includes(".") ? value.replace(/\.?0+$/, "") : value,
  );
}
