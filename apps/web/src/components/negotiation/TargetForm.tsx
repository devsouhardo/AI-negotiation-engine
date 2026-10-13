import { useState } from "react";
import type { ReactElement } from "react";

import { isApiError } from "@/api/client";
import { buttonClass } from "@/components/ui/button";

export type TargetFieldErrors = {
  target?: string;
  walkAway?: string;
};

/** The API's per-field messages for the target body, keyed by input. */
export function targetFieldErrors(error: unknown): TargetFieldErrors {
  if (!isApiError(error) || error.errors === undefined) return {};
  const result: TargetFieldErrors = {};
  for (const entry of error.errors) {
    const field = entry.loc.at(-1);
    if (field === "target_price") result.target ??= entry.msg;
    if (field === "walk_away_price") result.walkAway ??= entry.msg;
  }
  return result;
}

function PriceInput({
  label,
  id,
  value,
  error,
  disabled,
  onChange,
}: {
  label: string;
  id: string;
  value: string;
  error: string | undefined;
  disabled: boolean;
  onChange: (value: string) => void;
}): ReactElement {
  const errorId = `${id}-error`;
  return (
    <label className="grid gap-1 text-[11px] text-mut">
      {label}
      <input
        aria-label={label}
        aria-invalid={error === undefined ? undefined : true}
        aria-describedby={error === undefined ? undefined : errorId}
        className="w-32 rounded-md border border-line bg-bg px-2 py-1 text-xs text-fg"
        value={value}
        onChange={(event) => {
          onChange(event.target.value);
        }}
        disabled={disabled}
      />
      {error === undefined ? null : (
        <span id={errorId} className="max-w-48 text-bad">
          {error}
        </span>
      )}
    </label>
  );
}

/**
 * Target and walk-away for a round. Edit target (#799) opens it filled with the
 * current prices and a Cancel, so nothing about the round is lost by looking.
 */
export function TargetForm({
  disabled,
  errors = {},
  initial,
  submitLabel = "Set target",
  onCancel,
  onSubmit,
}: {
  disabled: boolean;
  errors?: TargetFieldErrors;
  initial?: { target: string; walkAway: string };
  submitLabel?: string;
  onCancel?: () => void;
  onSubmit: (target: string, walkAway: string) => void;
}): ReactElement {
  const [target, setTarget] = useState(initial?.target ?? "");
  const [walkAway, setWalkAway] = useState(initial?.walkAway ?? "");
  return (
    <form
      className="mt-3 flex flex-wrap items-start gap-3"
      onSubmit={(event) => {
        event.preventDefault();
        onSubmit(target, walkAway);
      }}
    >
      <PriceInput
        label="Target price"
        id="target-price"
        value={target}
        error={errors.target}
        disabled={disabled}
        onChange={setTarget}
      />
      <PriceInput
        label="Walk-away price"
        id="walk-away-price"
        value={walkAway}
        error={errors.walkAway}
        disabled={disabled}
        onChange={setWalkAway}
      />
      <button
        type="submit"
        className={`mt-4 ${buttonClass("primary")}`}
        disabled={disabled || target.trim() === "" || walkAway.trim() === ""}
      >
        {submitLabel}
      </button>
      {onCancel === undefined ? null : (
        <button type="button" className={`mt-4 ${buttonClass("ghost")}`} disabled={disabled} onClick={onCancel}>
          Cancel
        </button>
      )}
    </form>
  );
}
