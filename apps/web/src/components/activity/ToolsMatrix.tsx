import type { ReactElement } from "react";

import type { components } from "@/api/types";

type ToolRule = components["schemas"]["ToolRuleOut"];

export type MatrixState = "yes" | "via_control_plane" | "never";

/** Three colour states straight from the API's two fields: a tool the agent may
 *  call freely, one it may call only through a control-plane precondition, one never. */
export function matrixState(rule: ToolRule): MatrixState {
  if (!rule.agent_may_call) return "never";
  return rule.requires === "" ? "yes" : "via_control_plane";
}

const STATE_TEXT: Record<MatrixState, string> = {
  yes: "yes",
  via_control_plane: "via control plane",
  never: "never",
};

// A permission is not a running state, so the middle case is plain text, never yellow.
const STATE_CLASS: Record<MatrixState, string> = {
  yes: "text-ok",
  via_control_plane: "text-fg",
  never: "text-bad",
};

export type ToolsMatrixProps = {
  rules: ToolRule[];
};

export function ToolsMatrix({ rules }: ToolsMatrixProps): ReactElement {
  return (
    // Focusable so a keyboard can scroll the table sideways (axe scrollable-region-focusable).
    <div className="overflow-x-auto" tabIndex={0} aria-label="Tool permissions">
      <table className="w-full text-xs">
        <thead>
          <tr className="text-left text-mut">
            <th className="py-1 pr-3 font-normal">Tool</th>
            <th className="py-1 pr-3 font-normal">Agent may call</th>
            <th className="py-1 font-normal">Requires</th>
          </tr>
        </thead>
        <tbody>
          {rules.map((rule) => {
            const state = matrixState(rule);
            return (
              <tr
                key={rule.tool}
                data-testid={`tool-row-${rule.tool}`}
                className="border-t border-line/60 align-top"
              >
                <td className="py-1.5 pr-3 font-mono">{rule.tool}</td>
                <td className="py-1.5 pr-3">
                  <span data-state={state} className={STATE_CLASS[state]}>
                    {STATE_TEXT[state]}
                  </span>
                </td>
                <td className="py-1.5 text-mut">
                  {rule.requires === ""
                    ? "none (read-only, produces facts)"
                    : rule.requires}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
