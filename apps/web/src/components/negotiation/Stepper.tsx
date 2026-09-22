import type { ReactElement } from "react";

import {
  NEGOTIATION_STATES,
  type NegotiationState,
} from "@/lib/negotiationActions";

export type StepStatus = "done" | "current" | "upcoming";

const OUTCOME_CLASS: Partial<Record<NegotiationState, string>> = {
  WAITING_APPROVAL: "border-warn text-warn",
  COUNTER: "border-warn text-warn",
  ACCEPT: "border-ok text-ok",
  REJECT: "border-bad text-bad",
};

function stepClass(status: StepStatus, step: NegotiationState): string {
  if (status === "current") return OUTCOME_CLASS[step] ?? "border-fg text-fg";
  if (status === "done") return "border-mut text-mut";
  return "border-line text-dim";
}

/**
 * The ten-state stepper (plan section 7). No animation, per CLAUDE.md golden
 * rule 13 ("no continuously repainting animations") -- state moves are
 * discrete, not transitions.
 */
export function Stepper({ state }: { state: NegotiationState }): ReactElement {
  const currentIndex = NEGOTIATION_STATES.indexOf(state);
  return (
    <ol
      aria-label="Negotiation state"
      className="flex flex-wrap gap-2 text-[10px] uppercase tracking-wide"
    >
      {NEGOTIATION_STATES.map((step, index) => {
        const status: StepStatus =
          index < currentIndex ? "done" : index === currentIndex ? "current" : "upcoming";
        return (
          <li
            key={step}
            data-testid={`step-${step}`}
            data-status={status}
            className={`border px-1.5 py-0.5 ${stepClass(status, step)}`}
          >
            {step}
          </li>
        );
      })}
    </ol>
  );
}
