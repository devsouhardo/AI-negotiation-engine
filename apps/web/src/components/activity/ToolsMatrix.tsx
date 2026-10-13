import type { ReactElement } from "react";

import type { components } from "@/api/types";

import { checkedBy, mayState, toolLabel, type MayState } from "./words";

type ToolRule = components["schemas"]["ToolRuleOut"];

const MAY_TEXT: Record<MayState, string> = {
  yes: "yes",
  after_approval: "after approval",
  never: "never",
};

// After approval waits on a person (amber); never is held for good (red).
const MAY_CLASS: Record<MayState, string> = {
  yes: "text-fg",
  after_approval: "text-need",
  never: "text-bad",
};

/** What the AI may do, in the API's code order, as actions in words: no tool codes. */
export function ToolsMatrix({ rules }: { rules: ToolRule[] }): ReactElement {
  return (
    <div className="mt-3">
      <p className="mb-2 text-xs text-mut">What the AI may do. Fixed in code; nothing the AI writes can change it.</p>
      {/* Focusable so a keyboard can scroll the table sideways (axe scrollable-region-focusable). */}
      <div className="overflow-x-auto" tabIndex={0} aria-label="What the AI may do">
        <table className="w-full text-xs">
          <thead>
            <tr className="text-left text-[11px] text-dim">
              <th className="py-1.5 pr-3 font-normal">Action</th>
              <th className="py-1.5 pr-3 font-normal">AI may</th>
              <th className="py-1.5 font-normal">Checked by</th>
            </tr>
          </thead>
          <tbody>
            {rules.map((rule) => {
              const state = mayState(rule);
              return (
                <tr key={rule.tool} data-testid={`tool-row-${rule.tool}`} className="border-t border-[#161616] align-top">
                  <td className="py-1.5 pr-3">{toolLabel(rule.tool)}</td>
                  <td className="whitespace-nowrap py-1.5 pr-3">
                    <span data-state={state} className={MAY_CLASS[state]}>
                      {MAY_TEXT[state]}
                    </span>
                  </td>
                  <td className="py-1.5 text-mut">{checkedBy(rule)}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}
