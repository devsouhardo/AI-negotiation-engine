import { fireEvent, render as rtlRender, screen } from "@testing-library/react";
import type { ReactElement } from "react";
import { describe, expect, it, vi } from "vitest";

import type { components } from "@/api/types";
import { routerWrapper } from "@/test/router";

// The detail's buttons are router Links.
const render = (ui: ReactElement) => rtlRender(ui, { wrapper: routerWrapper() });

import { OpportunityDetail } from "./OpportunityDetail";
import { OpportunityTable } from "./OpportunityTable";

type Opportunity = components["schemas"]["OpportunityOut"];
type OpportunityDetailOut = components["schemas"]["OpportunityDetailOut"];

const NOW = "2026-09-05T08:16:00Z";

function opportunity(
  confidence: Opportunity["confidence"],
  overrides: Partial<Opportunity> = {},
): Opportunity {
  return {
    id: "11111111-1111-7111-8111-111111111111",
    kind: "cheaper_quote",
    status: "open",
    confidence,
    title: "Nitrile gloves M: Meridian quote below Apex baseline",
    supplier: {
      id: "22222222-2222-7222-8222-222222222222",
      name: "Meridian Supplies",
    },
    item: {
      id: "33333333-3333-7333-8333-333333333333",
      name: "Nitrile gloves, medium",
    },
    identified_savings: confidence === "unverified" ? null : "3840.00",
    currency: "USD",
    annual_volume: "120000",
    can_negotiate: true,
    negotiate_block_reason: null,
    dismiss_reason: null,
    last_scanned_at: NOW,
    created_at: NOW,
    updated_at: NOW,
    ...overrides,
  };
}

function detail(
  confidence: Opportunity["confidence"],
  overrides: Partial<OpportunityDetailOut> = {},
): OpportunityDetailOut {
  return {
    ...opportunity(confidence),
    baseline_observation_id: "44444444-4444-7444-8444-444444444444",
    alternative_type: "quote_line",
    alternative_id: "55555555-5555-7555-8555-555555555555",
    evidence_chain: [
      {
        evidence_id: "66666666-6666-7666-8666-666666666666",
        role: "baseline",
        source_type: "price_observation",
        source_id: "44444444-4444-7444-8444-444444444444",
        quoted_text: "Apex invoice baseline: 0.520 USD/each",
        page: null,
        document_id: null,
        source_summary: { normalized_unit_price: "0.520" },
      },
      {
        evidence_id: "77777777-7777-7777-8777-777777777777",
        role: "quote",
        source_type: "quote_line",
        source_id: "55555555-5555-7555-8555-555555555555",
        quoted_text: "Meridian landed quote: 0.488 USD/each",
        page: null,
        document_id: null,
        source_summary: { quoted_price: "0.55" },
      },
      {
        evidence_id: "88888888-8888-7888-8888-888888888888",
        role: "calc",
        source_type: "price_observation",
        source_id: "44444444-4444-7444-8444-444444444444",
        quoted_text: "(0.520 - 0.488) x 120,000 = 3,840.00 USD/yr",
        page: null,
        document_id: null,
        source_summary: {},
      },
    ],
    ...overrides,
  };
}

describe("opportunities", () => {
  it("unverified rows render 'not shown' never a number", () => {
    const unsafePayload = opportunity("unverified", {
      identified_savings: "999999.99",
      title: "Sanitizer 5L: Delta quote, tax treatment unknown",
    });

    render(
      <OpportunityTable
        opportunities={[unsafePayload]}
        selectedId={null}
        onSelect={vi.fn()}
      />,
    );

    const row = screen.getByRole("row", { name: /Sanitizer 5L/ });
    expect(row).toHaveTextContent("not shown");
    expect(row).not.toHaveTextContent("999,999.99");
    expect(row).not.toHaveTextContent("999999.99");
  });

  it("table and detail show titles, never an id prefix (#621)", () => {
    const { container } = render(
      <>
        <OpportunityTable
          opportunities={[opportunity("verified")]}
          selectedId={null}
          onSelect={vi.fn()}
        />
        <OpportunityDetail
          opportunity={detail("verified")}
          onDismiss={vi.fn()}
          onStartNegotiation={vi.fn()}
        />
      </>,
    );

    expect(container.textContent).not.toMatch(/\b[0-9a-f]{8}\b/);
  });

  it("confidence note text per level", () => {
    const { rerender } = render(
      <OpportunityDetail
        opportunity={detail("verified")}
        onDismiss={vi.fn()}
        onStartNegotiation={vi.fn()}
      />,
    );
    expect(screen.getByRole("note")).toHaveTextContent(
      "Every input traces to a document below, so APRON may recommend acting on it.",
    );

    rerender(
      <OpportunityDetail
        opportunity={detail("probable")}
        onDismiss={vi.fn()}
        onStartNegotiation={vi.fn()}
      />,
    );
    expect(screen.getByRole("note")).toHaveTextContent(
      "One input is an assumption. A person checks it before anyone asks the supplier.",
    );

    rerender(
      <OpportunityDetail
        opportunity={detail("unverified")}
        onDismiss={vi.fn()}
        onStartNegotiation={vi.fn()}
      />,
    );
    expect(screen.getByRole("note")).toHaveTextContent(
      "The evidence is incomplete, so APRON shows no saving. It waits in Check.",
    );
  });

  it("action per confidence", () => {
    const start = vi.fn();
    const { rerender } = render(
      <OpportunityDetail
        opportunity={detail("verified")}
        onDismiss={vi.fn()}
        onStartNegotiation={start}
      />,
    );
    fireEvent.click(screen.getByRole("button", { name: "Start negotiation" }));
    expect(start).toHaveBeenCalledOnce();

    rerender(
      <OpportunityDetail
        opportunity={detail("verified", {
          can_negotiate: false,
          negotiate_block_reason:
            "Supplier score 55 is below the policy minimum of 60.",
        })}
        onDismiss={vi.fn()}
        onStartNegotiation={start}
      />,
    );
    const disabled = screen.getByRole("button", {
      name: "Start negotiation",
    });
    expect(disabled).toBeDisabled();
    expect(
      screen.getByText("Supplier score 55 is below the policy minimum of 60."),
    ).toBeInTheDocument();

    rerender(
      <OpportunityDetail
        opportunity={detail("probable")}
        onDismiss={vi.fn()}
        onStartNegotiation={start}
      />,
    );
    expect(
      screen.getByRole("link", { name: "Check the assumption" }),
    ).toHaveAttribute("href", "/review");

    rerender(
      <OpportunityDetail
        opportunity={detail("unverified")}
        onDismiss={vi.fn()}
        onStartNegotiation={start}
      />,
    );
    expect(screen.getByRole("link", { name: "Open in Check" })).toHaveAttribute(
      "href",
      "/review",
    );
  });

  it("dismiss requires a reason", () => {
    const dismiss = vi.fn();
    render(
      <OpportunityDetail
        opportunity={detail("probable")}
        onDismiss={dismiss}
        onStartNegotiation={vi.fn()}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: "Dismiss" }));
    const confirm = screen.getByRole("button", { name: "Confirm dismiss" });
    expect(confirm).toBeDisabled();

    fireEvent.change(screen.getByLabelText("Dismiss reason"), {
      target: { value: "   " },
    });
    expect(confirm).toBeDisabled();

    fireEvent.change(screen.getByLabelText("Dismiss reason"), {
      target: { value: "Finance declined" },
    });
    fireEvent.click(confirm);
    expect(dismiss).toHaveBeenCalledWith("Finance declined");
  });

  it("Open negotiation targets the negotiation's own route", () => {
    const negotiationId = "88888888-8888-7888-8888-888888888888";
    const { rerender } = render(
      <OpportunityDetail
        opportunity={detail("verified", { status: "negotiating" })}
        negotiationId={negotiationId}
        onDismiss={vi.fn()}
        onStartNegotiation={vi.fn()}
      />,
    );
    expect(
      screen.getByRole("link", { name: "Open negotiation" }),
    ).toHaveAttribute("href", `/negotiations/${negotiationId}`);

    rerender(
      <OpportunityDetail
        opportunity={detail("verified", { status: "negotiating" })}
        onDismiss={vi.fn()}
        onStartNegotiation={vi.fn()}
      />,
    );
    expect(
      screen.getByRole("link", { name: "Open negotiation" }),
    ).toHaveAttribute(
      "href",
      "/negotiations?opportunityId=11111111-1111-7111-8111-111111111111",
    );
  });

  it("evidence chain names each step in words and shows the API's prices", () => {
    render(
      <OpportunityDetail
        opportunity={detail("verified")}
        onDismiss={vi.fn()}
        onStartNegotiation={vi.fn()}
      />,
    );

    const chain = screen.getByTestId("evidence-chain");
    expect(chain).toHaveTextContent("What you pay now");
    expect(chain).toHaveTextContent(
      "The math(0.520 - 0.488) x 120,000 = 3,840.00 USD/yr",
    );
    expect(screen.getByText("Saving a year").nextSibling).toHaveTextContent(
      "3,840.00 USD",
    );
    expect(
      screen.getByText("Alternative, landed").nextSibling,
    ).toHaveTextContent("0.550");
  });

  it("the list says confidence and status in words", () => {
    render(
      <OpportunityTable
        opportunities={[opportunity("probable", { status: "won" })]}
        selectedId={null}
        onSelect={vi.fn()}
      />,
    );

    const row = screen.getByRole("row", { name: /Nitrile gloves/ });
    expect(row).toHaveTextContent("Cheaper quote · Meridian Supplies · Won");
    expect(row).toHaveTextContent("Probable");
  });
});
