import { render, screen, within } from "@testing-library/react";
import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";

import type { components } from "@/api/types";

vi.mock("@tanstack/react-router", () => ({
  Link: ({ to, children, className }: { to: string; children: ReactNode; className?: string }) => (
    <a href={to} className={className}>
      {children}
    </a>
  ),
}));

import { EventsTable } from "./EventsTable";
import { Stages } from "./Stages";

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
  counts: { identified: 3, asked: 2, agreed: 1, realized: 1 },
  other_periods: 0,
};

const event: SavingsEvent = {
  id: "11111111-1111-7111-8111-111111111111",
  supplier_id: "22222222-2222-7222-8222-222222222222",
  supplier_name: "Bluepeak Logistics",
  item_id: "33333333-3333-7333-8333-333333333333",
  item_name: "Stretch film 500mm",
  negotiation_id: "77777777-7777-7777-8777-777777777777",
  status: "realized",
  confidence: "verified",
  baseline_date: "2026-07-02",
  baseline_source: "INV-8790 Bluepeak 2026-07-02",
  baseline_price: "4.850000",
  found_price: null,
  target_price: "4.600000",
  agreed_price: "4.680000",
  realized_price: "4.680000",
  quantity: "9600.000000",
  currency: "USD",
  identified_savings: "2400.000000",
  agreed_savings: "1632.000000",
  realized_savings: "1632.000000",
  identified_at: "2026-08-27T00:00:00Z",
  asked_at: "2026-08-27T00:00:00Z",
  agreed_at: "2026-08-27T00:00:00Z",
  realized_at: "2026-09-03T00:00:00Z",
  evidence_ids: ["44444444-4444-7444-8444-444444444444"],
  invoice_ids: ["55555555-5555-7555-8555-555555555555"],
  approval_id: "66666666-6666-7666-8666-666666666666",
  approved_by: "Lena Fischer",
  evidence: [
    {
      evidence_id: "88888888-8888-7888-8888-888888888881",
      role: "acceptance",
      source_type: "negotiation_message",
      reference: "Supplier email",
      date: "2026-08-27",
      supplier_name: "Bluepeak Logistics",
      href: "/negotiations/77777777-7777-7777-8777-777777777777",
    },
    {
      evidence_id: "88888888-8888-7888-8888-888888888882",
      role: "realization",
      source_type: "invoice_line",
      reference: "INV-8930",
      date: "2026-09-03",
      supplier_name: "Bluepeak Logistics",
      href: "/items/33333333-3333-7333-8333-333333333333",
    },
  ],
};

const asked: SavingsEvent = {
  ...event,
  id: "99999999-9999-7999-8999-999999999999",
  status: "asked",
  agreed_price: null,
  realized_price: null,
  agreed_savings: null,
  realized_savings: null,
  agreed_at: null,
  realized_at: null,
  invoice_ids: [],
  approval_id: null,
  approved_by: null,
  evidence: [],
};

function table(): HTMLElement {
  return screen.getByTestId("savings-events-table");
}

describe("savings stages", () => {
  it("bar widths relative to identified", () => {
    render(<Stages summary={summary} caption="Jul to Sep 2026" />);

    expect(screen.getByTestId("savings-stage-identified-bar")).toHaveStyle({ width: "100%" });
    expect(screen.getByTestId("savings-stage-asked-bar")).toHaveStyle({ width: "65.15%" });
    expect(screen.getByTestId("savings-stage-agreed-bar")).toHaveStyle({ width: "26.76%" });
    expect(screen.getByTestId("savings-stage-realized-bar")).toHaveStyle({ width: "12.76%" });
  });

  it("each stage shows its amount, how many savings it sums and what it means", () => {
    render(<Stages summary={summary} caption="Jul to Sep 2026" />);

    const identified = screen.getByTestId("savings-stage-identified");
    expect(within(identified).getByTestId("savings-stage-identified-amount")).toHaveTextContent("48,200.00");
    expect(identified).toHaveTextContent("3 savings · verified against your baseline");
    expect(screen.getByTestId("savings-stage-asked")).toHaveTextContent("2 savings · in asks you sent");
    expect(screen.getByTestId("savings-stage-agreed")).toHaveTextContent("1 saving · confirmed in writing");
    expect(screen.getByTestId("savings-stage-realized")).toHaveTextContent("1 saving · seen on a later invoice");
  });

  it("realized is the only green figure", () => {
    render(<Stages summary={summary} caption="Jul to Sep 2026" />);

    expect(screen.getByTestId("savings-stage-realized-amount")).toHaveClass("text-ok");
    for (const key of ["identified", "asked", "agreed"]) {
      expect(screen.getByTestId(`savings-stage-${key}-amount`)).not.toHaveClass("text-ok");
    }
    expect(screen.getByTestId("savings-stage-realized-bar")).toHaveClass("bg-ok");
    expect(screen.getByTestId("savings-stage-agreed-bar")).not.toHaveClass("bg-ok");
  });

  it("a first day shows all four stages at 0.00 with empty bars", () => {
    render(
      <Stages
        summary={{
          ...summary,
          identified: "0",
          identified_probable: "0",
          asked: "0",
          agreed: "0",
          realized: "0",
          counts: { identified: 0, asked: 0, agreed: 0, realized: 0 },
        }}
        caption="Oct to Dec 2026"
      />,
    );

    for (const key of ["identified", "asked", "agreed", "realized"]) {
      expect(screen.getByTestId(`savings-stage-${key}-amount`)).toHaveTextContent("0.00");
      expect(screen.getByTestId(`savings-stage-${key}-bar`)).toHaveStyle({ width: "0%" });
    }
    expect(screen.getByTestId("savings-stage-realized-amount")).not.toHaveClass("text-ok");
    expect(screen.getByTestId("savings-stage-identified")).toHaveTextContent("0 savings");
  });

  it("an unconvertible stage reads unavailable, never 0", () => {
    render(
      <Stages
        summary={{
          ...summary,
          identified: null,
          asked: null,
          unavailable: {
            identified: "no FX rate converts every amount into ZZZ",
            asked: "no FX rate converts every amount into ZZZ",
          },
        }}
        caption="Jul to Sep 2026"
      />,
    );

    expect(screen.getByTestId("savings-stage-identified-amount")).toHaveTextContent("Unavailable");
    expect(screen.getByTestId("savings-stage-asked-amount")).toHaveTextContent("Unavailable");
    expect(screen.getByTestId("savings-stage-agreed-bar").style.width).toBe("0%");
  });

  it("never renders a total or a sum", () => {
    render(<Stages summary={summary} caption="Jul to Sep 2026" />);

    expect(screen.queryByText(/total/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/108,?650/u)).not.toBeInTheDocument();
  });

  it("the line under the stages names currency, period and probable, not counted", () => {
    render(<Stages summary={summary} caption="Jul to Sep 2026" />);

    expect(screen.getByText(/USD a year · Jul to Sep 2026/u)).toHaveTextContent(
      "realized only once a later invoice or purchase order shows the agreed price",
    );
    expect(screen.getByText(/Probable, not counted:/u)).toHaveTextContent("Probable, not counted: 2,500.00");
  });
});

describe("savings by item", () => {
  it("shows dim none for a missing agreed or invoiced price and approver", () => {
    render(<EventsTable events={[asked]} timezone="UTC" />);

    const row = within(table()).getByTestId(`savings-event-row-${asked.id}`);
    expect(within(row).getAllByText("none")).toHaveLength(3);
  });

  it("each saving shows its track across the stages", () => {
    render(<EventsTable events={[event, asked]} timezone="UTC" />);

    const realizedTrack = within(within(table()).getByTestId(`savings-event-row-${event.id}`)).getByRole("img");
    expect([...realizedTrack.children].map((dot) => dot.getAttribute("data-state"))).toEqual([
      "done",
      "done",
      "done",
      "realized",
    ]);
    const askedTrack = within(within(table()).getByTestId(`savings-event-row-${asked.id}`)).getByRole("img");
    expect([...askedTrack.children].map((dot) => dot.getAttribute("data-state"))).toEqual([
      "done",
      "current",
      "todo",
      "todo",
    ]);
    expect(askedTrack).toHaveAccessibleName("Reached identified, asked");
  });

  it("the saving a year is the stage's own figure, green only once realized", () => {
    render(<EventsTable events={[event, asked]} timezone="UTC" />);

    const realized = within(table()).getByTestId(`savings-event-row-${event.id}`);
    expect(within(realized).getByText("1,632.00")).toHaveClass("text-ok");
    const askedRow = within(table()).getByTestId(`savings-event-row-${asked.id}`);
    expect(within(askedRow).getByText("2,400.00")).not.toHaveClass("text-ok");
  });

  it("names who approved", () => {
    render(<EventsTable events={[event]} timezone="UTC" />);

    expect(within(table()).getByTestId(`savings-event-row-${event.id}`)).toHaveTextContent("Lena Fischer");
  });

  it("evidence renders as links with invoice references", () => {
    render(<EventsTable events={[event]} timezone="UTC" />);

    const row = within(table()).getByTestId(`savings-event-row-${event.id}`);
    expect(within(row).getByRole("link", { name: /INV-8930 2026-09-03/u })).toHaveAttribute(
      "href",
      "/items/33333333-3333-7333-8333-333333333333",
    );
    expect(within(row).getByRole("link", { name: /Supplier email 2026-08-27/u })).toHaveAttribute(
      "href",
      "/negotiations/77777777-7777-7777-8777-777777777777",
    );
    // No raw evidence or invoice uuid reaches the cell.
    expect(within(row).queryByText(event.invoice_ids[0] ?? "")).toBeNull();
    expect(within(row).queryByText(event.evidence_ids[0] ?? "")).toBeNull();
  });

  it("on a phone each saving is a card with its track, figure and price move", () => {
    const identified = { ...asked, id: "identified-1", status: "identified" as const, target_price: null, agreed_price: null };
    const found = { ...identified, id: "found-1", found_price: "4.488000" };
    render(<EventsTable events={[event, asked, identified, found]} timezone="UTC" />);

    const card = screen.getByTestId(`savings-event-card-${event.id}`);
    expect(card).toHaveTextContent("Stretch film 500mm");
    expect(card).toHaveTextContent("4.850 to 4.680 · seen on 1 invoice");
    expect(within(card).getByRole("img")).toHaveAccessibleName("Reached identified, asked, agreed, realized");
    expect(screen.getByTestId(`savings-event-card-${asked.id}`)).toHaveTextContent(
      "Asked Aug 27, 2026 · 4.850 to 4.600",
    );
    // No price to move to: the baseline alone. Found at a price: the move to it (#797).
    expect(screen.getByTestId("savings-event-card-identified-1")).toHaveTextContent(/· baseline 4\.850$/u);
    expect(screen.getByTestId("savings-event-card-found-1")).toHaveTextContent(/Identified Aug 27, 2026 · 4\.850 to 4\.488$/u);
  });
});
