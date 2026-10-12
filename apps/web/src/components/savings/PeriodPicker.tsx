import type { ReactElement } from "react";

import { FilterTabs } from "@/components/ui/FilterTabs";
import { isInverted, type PeriodPreset } from "@/lib/savingsPeriod";

export type SavingsPeriodSelection = {
  from: string;
  to: string;
};

export type PeriodPickerProps = {
  value: SavingsPeriodSelection;
  presets: readonly PeriodPreset[];
  onChange: (value: SavingsPeriodSelection) => void;
};

const ERROR_ID = "savings-period-error";

/** Period presets beside the From and To months. A backwards period errors on the fields only. */
export function PeriodPicker({ value, presets, onChange }: PeriodPickerProps): ReactElement {
  const inverted = isInverted(value);
  const active = presets.find((preset) => preset.period.from === value.from && preset.period.to === value.to);
  const input = `rounded-md border bg-bg px-2 py-1 text-[11.5px] text-fg ${inverted ? "border-bad" : "border-line"}`;
  return (
    <fieldset className="text-xs">
      <legend className="sr-only">Savings period</legend>
      <div className="flex flex-wrap items-center gap-2">
        <FilterTabs
          tabs={presets.map(({ id, label }) => ({ id, label }))}
          active={active?.id}
          onChange={(id) => {
            const preset = presets.find((one) => one.id === id);
            if (preset !== undefined) onChange(preset.period);
          }}
        />
        <input
          type="month"
          aria-label="From month"
          aria-invalid={inverted}
          aria-describedby={inverted ? ERROR_ID : undefined}
          value={value.from}
          onChange={(event) => {
            onChange({ ...value, from: event.currentTarget.value });
          }}
          className={input}
        />
        <span className="text-dim">to</span>
        <input
          type="month"
          aria-label="To month"
          aria-invalid={inverted}
          aria-describedby={inverted ? ERROR_ID : undefined}
          value={value.to}
          onChange={(event) => {
            onChange({ ...value, to: event.currentTarget.value });
          }}
          className={input}
        />
      </div>
      {inverted ? (
        <p id={ERROR_ID} role="alert" className="mt-1 text-[11.5px] text-bad">
          Pick a From month on or before the To month.
        </p>
      ) : null}
    </fieldset>
  );
}
