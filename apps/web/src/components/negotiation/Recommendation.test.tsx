import { fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import type { ReactElement } from "react";
import { describe, expect, it } from "vitest";

import { negotiationActions } from "@/lib/negotiationActions";

import { ActionsBar } from "./ActionsBar";
import {
  Recommendation,
  preselectedAction,
  type ReassessResult,
} from "./Recommendation";

const RESULT: ReassessResult = {
  action: "accept",
  auto_drafted: false,
  proposed_target: null,
  reasons: ["counter_at_or_below_target"],
  round: 1,
  state: "COUNTER",
  target_price: "0.520000",
  walk_away_price: "0.580000",
};

function CounterBlock(): ReactElement {
  const [result, setResult] = useState<ReassessResult | null>(null);
  const specs = negotiationActions({
    state: "COUNTER",
    role: "buyer",
    allowedActions: [],
    firewallOk: null,
    approvalStatus: null,
    simulationEnabled: false,
  });
  return (
    <div>
      <ActionsBar
        specs={specs}
        role="buyer"
        preselected={preselectedAction(result)}
        onAction={(id) => {
          if (id === "reassess") setResult(RESULT);
        }}
      />
      {result !== null ? <Recommendation result={result} /> : null}
    </div>
  );
}

describe("reassess recommendation", () => {
  it("after Reassess the recommendation and reasons render", () => {
    render(<CounterBlock />);
    expect(screen.queryByTestId("recommendation")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Reassess" }));
    const panel = screen.getByTestId("recommendation");
    expect(panel).toHaveTextContent("Recommendation: accept the counter");
    expect(panel).toHaveTextContent(
      "The counter is at or below your target price.",
    );
    expect(panel).not.toHaveTextContent("counter_at_or_below_target");
    const accept = screen.getByRole("button", { name: "Accept counter" });
    expect(accept).toHaveAttribute("data-preselected", "true");
    expect(accept).toHaveFocus();
  });

  it("renders the proposed target and unknown codes readably", () => {
    render(
      <Recommendation
        result={{
          ...RESULT,
          action: "ask_again",
          proposed_target: "0.550000",
          reasons: ["counter_between_target_and_walk_away", "brand_new_code"],
        }}
      />,
    );
    const panel = screen.getByTestId("recommendation");
    expect(panel).toHaveTextContent("Recommendation: counter again at 0.550");
    expect(panel).toHaveTextContent("brand new code");
  });
});
