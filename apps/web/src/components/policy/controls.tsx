import type { ReactElement } from "react";

/**
 * An on/off switch: one native checkbox with the switch role, its track the box and its
 * knob a radial gradient that moves right when on. Name it with `label`; `describedBy`
 * points at the words for what the current state does.
 */
export function Switch({
  label,
  describedBy,
  checked,
  disabled,
  onChange,
}: {
  label: string;
  describedBy: string;
  checked: boolean;
  disabled: boolean;
  onChange: (checked: boolean) => void;
}): ReactElement {
  return (
    <input
      type="checkbox"
      role="switch"
      aria-label={label}
      aria-describedby={describedBy}
      checked={checked}
      disabled={disabled}
      onChange={(event) => {
        onChange(event.currentTarget.checked);
      }}
      className="h-4 w-7 shrink-0 cursor-pointer appearance-none rounded-full bg-[#2a2a2a] bg-[radial-gradient(circle,#8a8a8a_5.5px,transparent_6px)] bg-[length:16px_16px] bg-left bg-no-repeat transition-[background-color,background-position] duration-150 checked:bg-fg checked:bg-[radial-gradient(circle,#000_5.5px,transparent_6px)] checked:bg-right focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-fg disabled:cursor-not-allowed disabled:opacity-40"
    />
  );
}

/** A small padlock for a value the screen cannot change. */
export function LockIcon(): ReactElement {
  return (
    <svg
      aria-hidden="true"
      viewBox="0 0 24 24"
      className="inline size-3 shrink-0 fill-none stroke-current"
      strokeWidth={2}
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      <rect x="5" y="11" width="14" height="10" rx="2" />
      <path d="M8 11V7a4 4 0 0 1 8 0v4" />
    </svg>
  );
}
