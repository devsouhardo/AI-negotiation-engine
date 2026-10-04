import type { ReactElement } from "react";

import type { components } from "@/api/types";

type AutonomyOption = components["schemas"]["AutonomyOptionRead"];

export type AutonomySelectorProps = {
  level: number;
  options: AutonomyOption[];
  readOnly: boolean;
  onSelect: (level: number) => void;
};

export function AutonomySelector({ level, options, readOnly, onSelect }: AutonomySelectorProps): ReactElement {
  return (
    <div
      className="overflow-x-auto"
      tabIndex={0}
      aria-label="Autonomy levels"
    >
      {/* Focusable so a keyboard can scroll the table sideways (axe scrollable-region-focusable). */}
      <table className="w-full text-xs">
        <tbody>
          {options.map((option) => {
            const current = option.level === level;
            return (
              <tr key={option.level} className="border-b border-line/60 last:border-b-0">
                <td className="py-2 pr-3 w-10">
                  <button
                    type="button"
                    aria-pressed={current}
                    disabled={readOnly || !option.enabled}
                    title={option.reason ?? undefined}
                    onClick={() => {
                      onSelect(option.level);
                    }}
                    className={`border px-2 py-0.5 ${current ? "border-fg text-fg" : "border-line text-mut"} disabled:opacity-50`}
                  >
                    {option.level}
                  </button>
                </td>
                <td className={`py-2 ${current ? "" : "text-mut"}`}>
                  {option.label}
                  {option.reason === null ? null : <span className="text-dim"> ({option.reason})</span>}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
