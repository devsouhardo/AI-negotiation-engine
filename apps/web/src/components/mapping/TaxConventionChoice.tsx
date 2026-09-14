import type { ChangeEvent, ReactElement } from "react";

import type { components } from "@/api/types";

export type TaxConvention = components["schemas"]["TaxConvention"];

const TAX_CONVENTIONS: ReadonlyArray<{
  value: TaxConvention;
  label: string;
  description: string;
}> = [
  {
    value: "exclusive",
    label: "Exclusive",
    description: "Prices do not include tax.",
  },
  {
    value: "inclusive",
    label: "Inclusive",
    description: "Prices include tax; a tax rate may be needed to normalize them.",
  },
  {
    value: "per_row",
    label: "Per row",
    description: "Each row carries whether its price includes tax.",
  },
];

export type TaxConventionChoiceProps = {
  value: TaxConvention | null;
  onChange: (value: TaxConvention) => void;
  name?: string;
};

export function TaxConventionChoice({
  value,
  onChange,
  name = "tax-convention",
}: TaxConventionChoiceProps): ReactElement {
  const handleChange = (event: ChangeEvent<HTMLInputElement>): void => {
    const next = event.currentTarget.value;
    if (
      next === "exclusive" ||
      next === "inclusive" ||
      next === "per_row"
    ) {
      onChange(next);
    }
  };

  return (
    <fieldset className="space-y-2">
      <legend className="text-xs font-semibold">Tax convention</legend>
      <p className="text-xs text-mut">
        Required confirmation before prices can be imported.
      </p>
      <div className="grid gap-2 sm:grid-cols-3">
        {TAX_CONVENTIONS.map((convention) => (
          <label
            key={convention.value}
            className="flex cursor-pointer items-start gap-2 border border-line px-2 py-2 text-xs"
          >
            <input
              type="radio"
              name={name}
              value={convention.value}
              checked={value === convention.value}
              onChange={handleChange}
              className="mt-0.5 h-3 w-3"
            />
            <span>
              <span className="block font-semibold">{convention.label}</span>
              <span className="mt-1 block text-[11px] text-mut">
                {convention.description}
              </span>
            </span>
          </label>
        ))}
      </div>
    </fieldset>
  );
}
