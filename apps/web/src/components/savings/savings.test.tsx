import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import type { components } from "@/api/types";

import { EventsTable } from "./EventsTable";
import { StageBars } from "./StageBars";

type SavingsSummary = components["schemas"]["SavingsSummary"];
type SavingsEvent = components["schemas"]["SavingsEventRead"];

const summary: SavingsSummary = {
  identified: "48200.000000",
  identified_probable: "2500.000000",
  asked: "31400.000000",
  agreed: "12900.000000",
  realized: "6150.000000",
  currency: "USD",
  period: { from: "2026-07-01", to: "2026-09-30" },
};

const event: SavingsEvent = {
  id: "11111111-1111-7111-8111-111111111111",
  supplier_id: "22222222-2222-7222-8222-222222222222",
  supplier_name: "Bluepeak Logistics",
  item_id: "33333333-3333-7333-8333-333333333333",
  item_name: "Stretch film 500mm",
  status: "realized",
  confidence: "verified",
  baseline_date: "2026-07-02",
  baseline_source: "INV-8790 Bluepeak 2026-07-02",
  baseline_price: "4.850000",
  target_price: "4.600000",
  agreed_price: "4.680000",
  realized_price: "4.680000",
  quantity: "9600.000000",
  currency: "USD",
  identified_savings: "1632.000000",
  agreed_savings: "1632.000000",
  realized_savings: "1632.000000",
  identified_at: "2026-08-27T00:00:00Z",
  asked_at: "2026-08-27T00:00:00Z",
  agreed_at: "2026-08-27T00:00:00Z",
  realized_at: "2026-09-03T00:00:00Z",
  evidence_ids: ["44444444-4444-7444-8444-444444444444"],
  invoice_ids: ["55555555-5555-7555-8555-555555555555"],
  approval_id: "66666666-6666-7666-8666-666666666666",
};

describe("savings", () => {
  it("bar widths relative to identified", () => {
    render(<StageBars summary={summary} />);

    expect(screen.getByTestId("savings-stage-identified-bar")).toHaveStyle({
      width: "100%",
    });
    expect(screen.getByTestId("savings-stage-asked-bar")).toHaveStyle({
      width: "65.15%",
    });
    expect(screen.getByTestId("savings-stage-agreed-bar")).toHaveStyle({
      width: "26.76%",
    });
    expect(screen.getByTestId("savings-stage-realized-bar")).toHaveStyle({
      width: "12.76%",
    });
  });

  it("never renders a total or a sum", () => {
    render(<StageBars summary={summary} />);

    expect(screen.queryByText(/total/i)).not.toBeInTheDocument();
    expect(screen.queryByText("108650")).not.toBeInTheDocument();
    expect(screen.queryByText("108,650")).not.toBeInTheDocument();
  });

  it("probable shown separately", () => {
    render(<StageBars summary={summary} />);

    expect(screen.getByText("Probable")).toBeInTheDocument();
    expect(screen.getByText("2,500")).toBeInTheDocument();
    expect(screen.getByTestId("savings-stage-probable-bar")).toHaveClass(
      "savings-probable",
    );
  });

  it("event rows show dashes for missing agreed or realized", () => {
    render(
      <EventsTable
        events={[
          {
            ...event,
            agreed_price: null,
            realized_price: null,
            agreed_savings: null,
            realized_savings: null,
          },
        ]}
      />,
    );

    const row = screen.getByTestId(`savings-event-row-${event.id}`);
    expect(within(row).getAllByText("-")).toHaveLength(4);
  });
});
