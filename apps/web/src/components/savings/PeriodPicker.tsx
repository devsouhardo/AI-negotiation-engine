import type { ReactElement } from "react";

import { isInverted } from "@/lib/savingsPeriod";

export type SavingsPeriodSelection = {
  from: string;
  to: string;
};

export type PeriodPickerProps = {
  value: SavingsPeriodSelection;
  onChange: (value: SavingsPeriodSelection) => void;
};

export function PeriodPicker({
  value,
  onChange,
}: PeriodPickerProps): ReactElement {
  const inverted = isInverted(value);
  return (
    <fieldset className="flex flex-wrap items-end gap-3 text-xs">
      <legend className="sr-only">Savings period</legend>
      <label className="grid gap-1 text-mut">
        From month
        <input
          type="month"
          aria-label="From month"
          aria-invalid={inverted}
          max={value.to === "" ? undefined : value.to}
          value={value.from}
          onChange={(event) => {
            onChange({ ...value, from: event.currentTarget.value });
          }}
          className="border border-line bg-sur px-2 py-1 text-fg"
        />
      </label>
      <label className="grid gap-1 text-mut">
        To month
        <input
          type="month"
          aria-label="To month"
          aria-invalid={inverted}
          min={value.from === "" ? undefined : value.from}
          value={value.to}
          onChange={(event) => {
            onChange({ ...value, to: event.currentTarget.value });
          }}
          className="border border-line bg-sur px-2 py-1 text-fg"
        />
      </label>
      {inverted ? (
        <p role="alert" className="text-bad">
          From month must not be after To month.
        </p>
      ) : null}
    </fieldset>
  );
}
