import type { ReactElement } from "react";

import { formatPrice } from "@/lib/format";

type Classification = Readonly<Record<string, unknown>>;

/** Parsed reply fields worth showing a buyer, in display order. */
const FIELDS: ReadonlyArray<{
  key: string;
  label: string;
  format: (value: unknown) => string;
}> = [
  {
    key: "counter_price",
    label: "Counter price",
    format: (value) => formatPrice(String(value)),
  },
  { key: "currency", label: "Currency", format: String },
  { key: "unit", label: "Unit", format: String },
  { key: "moq", label: "Minimum order", format: String },
  {
    key: "terms_days",
    label: "Payment terms",
    format: (value) => `${String(value)} days`,
  },
  { key: "valid_until", label: "Valid until", format: String },
];

/** The parsed supplier counter as labelled fields, never a raw key dump. */
export function CounterFields({
  classification,
}: {
  classification: Classification | null | undefined;
}): ReactElement | null {
  const rows = FIELDS.filter(
    ({ key }) =>
      classification?.[key] !== undefined && classification[key] !== null,
  );
  if (classification == null || rows.length === 0) return null;
  return (
    <dl
      data-testid="counter-fields"
      className="mt-2 grid grid-cols-[max-content_1fr] gap-x-4 gap-y-1 text-xs"
    >
      {rows.map(({ key, label, format }) => (
        <div key={key} className="contents">
          <dt className="text-mut">{label}</dt>
          <dd>{format(classification[key])}</dd>
        </div>
      ))}
    </dl>
  );
}

/** ACCEPT copy: who accepted depends on whether the buyer took a counter. */
export function acceptedCopy(
  classification: Classification | null | undefined,
  targetPrice: string | null,
): string {
  const price = formatPrice(targetPrice);
  if (
    classification?.kind !== "accept" &&
    classification?.written_confirmation === true
  ) {
    return `You accepted the supplier's counter of ${price}.`;
  }
  return `Supplier accepted ${price} in writing.`;
}
