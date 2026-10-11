import type { ReactElement } from "react";

import type { components } from "@/api/types";

export type TaxConvention = components["schemas"]["TaxConvention"];

// `term` leads each accessible name so the API's word for it stays findable.
const TAX_CONVENTIONS: ReadonlyArray<{
  value: TaxConvention;
  term: string;
  label: string;
}> = [
  { value: "exclusive", term: "Exclusive", label: "Without tax" },
  { value: "inclusive", term: "Inclusive", label: "Including tax" },
  { value: "per_row", term: "Per row", label: "Mixed, per row" },
];

export type TaxConventionChoiceProps = {
  value: TaxConvention | null;
  onChange: (value: TaxConvention) => void;
  disabled?: boolean;
};

/** How the file's prices relate to tax, as chips. Nothing is preselected: prices import only once a person says. */
export function TaxConventionChoice({
  value,
  onChange,
  disabled = false,
}: TaxConventionChoiceProps): ReactElement {
  return (
    <fieldset
      className="rounded-md border border-line px-3 pb-3"
      disabled={disabled}
    >
      <legend className="px-1 text-[11px] text-dim">
        Prices in this file are
      </legend>
      <div className="mt-1 flex flex-wrap gap-2">
        {TAX_CONVENTIONS.map((convention) => (
          <label
            key={convention.value}
            className="cursor-pointer rounded-md border border-line px-3 py-1.5 text-xs text-mut transition-colors duration-150 hover:border-fg has-checked:border-fg has-checked:bg-sur2 has-checked:text-fg has-focus-visible:outline-2 has-focus-visible:outline-fg has-disabled:cursor-not-allowed has-disabled:opacity-60"
          >
            <input
              type="radio"
              name="tax-convention"
              value={convention.value}
              checked={value === convention.value}
              onChange={() => {
                onChange(convention.value);
              }}
              className="sr-only"
            />
            <span className="sr-only">{convention.term}: </span>
            {convention.label}
          </label>
        ))}
      </div>
    </fieldset>
  );
}
