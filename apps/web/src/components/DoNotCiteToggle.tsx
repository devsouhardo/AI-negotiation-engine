import type { ReactElement } from "react";

export type DoNotCiteToggleProps = {
  checked: boolean;
  disabled?: boolean;
  busy?: boolean;
  onChange: (checked: boolean) => void;
  supplierName?: string;
};

export function DoNotCiteToggle({
  checked,
  disabled = false,
  busy = false,
  onChange,
  supplierName,
}: DoNotCiteToggleProps): ReactElement {
  const label = checked
    ? "Never quoted to other suppliers"
    : "Prices may be quoted to other suppliers";
  const inputLabel = supplierName
    ? `Do not cite ${supplierName}`
    : "Do not cite supplier";

  return (
    <label className="flex items-center gap-2 text-xs">
      <input
        aria-label={inputLabel}
        checked={checked}
        disabled={disabled || busy}
        type="checkbox"
        onChange={(event) => {
          onChange(event.target.checked);
        }}
      />
      <span className={checked ? "text-fg" : "text-mut"}>{label}</span>
    </label>
  );
}
