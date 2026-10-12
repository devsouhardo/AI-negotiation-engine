import type { ReactElement } from "react";

import { ErrorState } from "@/components/ui/states";

export type DoNotCiteToggleProps = {
  checked: boolean;
  /** Only an admin may change it; a buyer sees the switch locked. */
  canChange: boolean;
  /** A change is being saved. */
  busy?: boolean;
  onChange: (checked: boolean) => void;
  supplierName: string;
  /** Why it is on or off, e.g. "On since Nov 11, 2025: CON-11 says pricing is confidential." */
  reason?: string | undefined;
  /** The last change failed; the switch still shows the saved value. */
  failed?: boolean;
  onRetry?: () => void;
};

/**
 * Do not cite as a switch on the supplier record: what it means, why it is on, and who may
 * change it. The switch shows the saved value, so it moves only once a change is saved.
 */
export function DoNotCiteToggle({
  checked,
  canChange,
  busy = false,
  onChange,
  supplierName,
  reason,
  failed = false,
  onRetry,
}: DoNotCiteToggleProps): ReactElement {
  const who = canChange
    ? "Admins can change it; each change is written to the audit log."
    : "Only an admin can change this.";
  return (
    <div className="mt-3 rounded-[9px] border border-line px-3 py-2.5 text-xs">
      <div className="flex items-start gap-2.5">
        <button
          type="button"
          role="switch"
          aria-checked={checked}
          aria-label={`Do not cite ${supplierName}`}
          disabled={!canChange || busy}
          className={`relative mt-px h-4 w-7 shrink-0 rounded-full transition-colors duration-150 disabled:cursor-not-allowed ${checked ? "bg-fg" : "bg-[#2a2a2a]"} ${canChange ? "" : "opacity-40"}`}
          onClick={() => {
            onChange(!checked);
          }}
        >
          <span
            aria-hidden="true"
            className={`absolute top-0.5 size-3 rounded-full transition-[left] duration-150 ${checked ? "left-3.5 bg-bg" : "left-0.5 bg-idle"}`}
          />
        </button>
        <div className="min-w-0">
          <p>
            <span className="font-medium">Do not cite</span>{" "}
            <span className="text-mut">
              {checked ? "Never quoted to other suppliers." : "May be quoted to other suppliers."}
            </span>
          </p>
          <p className="mt-0.5 text-[11.5px] text-mut">{reason === undefined ? who : `${reason} ${who}`}</p>
        </div>
      </div>
      {failed ? (
        <ErrorState
          message={`Couldn't change Do not cite: the change was not saved. It is still ${checked ? "on" : "off"}.`}
          {...(onRetry === undefined ? {} : { onRetry })}
        />
      ) : null}
    </div>
  );
}
