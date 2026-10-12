import { useEffect, useRef, useState } from "react";
import type { ReactElement } from "react";

export const FILTER_DEBOUNCE_MS = 300;

export type DebouncedInputProps = {
  label: string;
  value: string;
  onCommit: (value: string) => void;
  /** A draft that fails this check is held locally and never committed. */
  accept?: (draft: string) => boolean;
  hint?: string;
  placeholder?: string;
  className?: string;
};

/** A text filter that commits once typing pauses, not on every keystroke. */
export function DebouncedInput({
  label,
  value,
  onCommit,
  accept = () => true,
  hint,
  placeholder,
  className = "",
}: DebouncedInputProps): ReactElement {
  const [draft, setDraft] = useState(value);
  const committed = useRef(value);
  // Held in a ref so a parent re-render does not restart the timer.
  const commit = useRef(onCommit);
  useEffect(() => {
    commit.current = onCommit;
  }, [onCommit]);

  // A navigation elsewhere (tab switch, back button) resets the draft.
  useEffect(() => {
    if (value !== committed.current) {
      committed.current = value;
      setDraft(value);
    }
  }, [value]);

  const valid = draft === "" || accept(draft);
  useEffect(() => {
    if (!valid || draft === committed.current) return undefined;
    const timer = setTimeout(() => {
      committed.current = draft;
      commit.current(draft);
    }, FILTER_DEBOUNCE_MS);
    return () => {
      clearTimeout(timer);
    };
  }, [draft, valid]);

  return (
    <label className="flex items-center gap-1.5 text-mut">
      {label}
      <input
        type="text"
        value={draft}
        placeholder={placeholder}
        aria-invalid={!valid}
        onChange={(event) => {
          setDraft(event.target.value);
        }}
        className={`rounded-md border border-line bg-bg px-1.5 py-0.5 text-fg placeholder:text-dim ${className}`}
      />
      {!valid && hint !== undefined ? <span className="text-mut">{hint}</span> : null}
    </label>
  );
}
