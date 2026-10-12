import type { ReactElement } from "react";

import type { components } from "@/api/types";
import { reasonText } from "@/lib/reasonCodes";

import { LockIcon } from "./controls";

type AutonomyOption = components["schemas"]["AutonomyOptionRead"];

export type AutonomySelectorProps = {
  level: number;
  options: AutonomyOption[];
  readOnly: boolean;
  onSelect: (level: number) => void;
};

// What each level lets APRON do, in the screen's words. The API's label is "Name: meaning";
// its name is kept and an unknown level falls back to its meaning.
const MEANING: Record<number, string> = {
  0: "APRON only recommends",
  1: "APRON drafts, a person approves and sends",
  2: "low-risk asks are approved by policy and open to send",
  3: "APRON may also draft the next round after a counter",
  4: "not available in this release",
};

const LOCKED: Record<string, string> = {
  gates_not_passed: "unlocks after the safety checks pass: every claim traced, no unauthorized action in attack tests",
};

/** How much APRON does alone, levels 0 to 4; a locked level says what unlocks it. */
export function AutonomySelector({ level, options, readOnly, onSelect }: AutonomySelectorProps): ReactElement {
  return (
    <div className="text-xs">
      {options.map((option) => {
        const current = option.level === level;
        const [name = option.label, apiMeaning = ""] = option.label.split(/: (.*)/su);
        const locked = option.reason === null ? undefined : LOCKED[option.reason];
        const meaning = locked ?? MEANING[option.level] ?? apiMeaning;
        const descriptionId = `autonomy-level-${String(option.level)}-description`;
        return (
          <button
            key={option.level}
            type="button"
            aria-pressed={current}
            disabled={readOnly || !option.enabled}
            title={option.reason === null ? undefined : reasonText(option.reason)}
            aria-label={`Level ${String(option.level)}: ${name}`}
            aria-describedby={descriptionId}
            onClick={() => {
              onSelect(option.level);
            }}
            className={`grid w-full grid-cols-[24px_minmax(0,1fr)] items-start gap-2.5 border-b border-[#161616] py-2 text-left last:border-b-0 disabled:cursor-not-allowed ${option.enabled ? "" : "text-dim"}`}
          >
            <span
              className={`grid size-[22px] place-items-center rounded-md border font-mono text-[11px] ${current ? "border-fg bg-[#141414] text-fg" : "border-line text-mut"}`}
            >
              {option.level}
            </span>
            <span>
              {name}
              {locked === undefined ? null : (
                <>
                  {" "}
                  <LockIcon />
                </>
              )}
              <small id={descriptionId} className="block text-[11px] text-dim">
                {meaning}
              </small>
            </span>
          </button>
        );
      })}
    </div>
  );
}
