import type { ReactElement } from "react";

import type { Tone } from "./status";

export type FilterTab<Id extends string> = {
  id: Id | undefined;
  label: string;
  count?: number | undefined;
  /** Colors a non-zero count; status colors only (e.g. "need" for packs to confirm). */
  tone?: Tone | undefined;
};

const COUNT_TONE: Record<Tone, string> = {
  work: "text-work",
  idle: "text-idle",
  need: "text-need",
  bad: "text-bad",
  ok: "text-ok",
};

/** "All 20 · Not cited 16 · Below minimum 1": pressed-button filters above a list. `undefined` is All. */
export function FilterTabs<Id extends string>({
  tabs,
  active,
  onChange,
}: {
  tabs: readonly FilterTab<Id>[];
  active: Id | undefined;
  onChange: (id: Id | undefined) => void;
}): ReactElement {
  return (
    <div className="flex flex-wrap items-center gap-1">
      {tabs.map((tab) => {
        const pressed = tab.id === active;
        return (
          <button
            key={tab.label}
            type="button"
            aria-pressed={pressed}
            className={`rounded-md px-2.5 py-1 text-[11.5px] transition-colors duration-150 ${pressed ? "bg-[#1a1a1a] text-fg" : "text-mut hover:text-fg"}`}
            onClick={() => {
              onChange(tab.id);
            }}
          >
            {tab.label}
            {tab.count === undefined ? null : " "}
            {tab.count === undefined ? null : (
              <span
                className={`font-mono text-[10.5px] ${tab.count > 0 && tab.tone !== undefined ? COUNT_TONE[tab.tone] : "text-dim"}`}
              >
                {tab.count}
              </span>
            )}
          </button>
        );
      })}
    </div>
  );
}
