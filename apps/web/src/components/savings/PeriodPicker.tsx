import type { ReactElement } from "react";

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
  return (
    <fieldset className="flex flex-wrap items-end gap-3 text-xs">
      <legend className="sr-only">Savings period</legend>
      <label className="grid gap-1 text-mut">
        From month
        <input
          type="month"
          aria-label="From month"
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
          value={value.to}
          onChange={(event) => {
            onChange({ ...value, to: event.currentTarget.value });
          }}
          className="border border-line bg-sur px-2 py-1 text-fg"
        />
      </label>
    </fieldset>
  );
}
