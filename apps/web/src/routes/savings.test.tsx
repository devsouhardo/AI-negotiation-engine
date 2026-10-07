import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { useState } from "react";
import type { ReactElement } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { SavingsPeriodSelection } from "@/components/savings/PeriodPicker";
import { currentQuarter, periodCaption } from "@/lib/savingsPeriod";

const mocks = vi.hoisted(() => ({ GET: vi.fn() }));

vi.mock("@/lib/apiClient", () => ({ apiClient: mocks }));

import { Route, SavingsView } from "./savings";

type Query = { from?: string; to?: string };

const SE_77 = "11111111-1111-7111-8111-111111111111";
const GLOVES = "22222222-2222-7222-8222-222222222222";

function summary(query: Query, realized: string): object {
  return {
    identified: realized,
    identified_probable: "0",
    asked: realized,
    agreed: realized,
    realized,
    currency: "USD",
    period: { from: query.from ?? null, to: query.to ?? null },
  };
}

function event(id: string, item: string): object {
  return {
    id,
    supplier_id: "33333333-3333-7333-8333-333333333333",
    supplier_name: "Bluepeak Logistics",
    item_id: "44444444-4444-7444-8444-444444444444",
    item_name: item,
    negotiation_id: null,
    status: "identified",
    confidence: "verified",
    baseline_date: "2026-07-02",
    baseline_source: "invoice",
    baseline_price: "4.850000",
    target_price: null,
    agreed_price: null,
    realized_price: null,
    quantity: "9600.000000",
    currency: "USD",
    identified_savings: "1632.000000",
    agreed_savings: null,
    realized_savings: null,
    identified_at: "2026-08-27T00:00:00Z",
    asked_at: null,
    agreed_at: null,
    realized_at: null,
    evidence_ids: [],
    invoice_ids: [],
    approval_id: null,
    evidence: [],
  };
}

function Harness({
  initial,
}: {
  initial: SavingsPeriodSelection;
}): ReactElement {
  const [period, setPeriod] = useState(initial);
  return <SavingsView period={period} onPeriodChange={setPeriod} />;
}

function renderView(initial: SavingsPeriodSelection): void {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  render(
    <QueryClientProvider client={queryClient}>
      <Harness initial={initial} />
    </QueryClientProvider>,
  );
}

describe("savings period", () => {
  beforeEach(() => {
    mocks.GET.mockReset();
    mocks.GET.mockImplementation(
      (path: string, init?: { params?: { query?: Query } }) => {
        const query = init?.params?.query ?? {};
        const q3 = query.from === "2026-07-01";
        if (path === "/savings/summary") {
          return Promise.resolve({ data: summary(query, q3 ? "1632" : "0") });
        }
        if (path === "/savings/events") {
          return Promise.resolve({
            data: q3
              ? [event(SE_77, "Stretch film")]
              : [event(GLOVES, "Nitrile gloves")],
          });
        }
        throw new Error(`Unexpected GET ${path}`);
      },
    );
  });

  it("caption, figures and events follow the selected period", async () => {
    renderView({ from: "2026-07", to: "2026-09" });

    expect(await screen.findByText(/Q3 2026/u)).toBeInTheDocument();
    expect(await screen.findByText("Stretch film")).toBeInTheDocument();
    expect(mocks.GET).toHaveBeenCalledWith("/savings/events", {
      params: { query: { from: "2026-07-01", to: "2026-09-30" } },
    });

    fireEvent.change(screen.getByLabelText("To month"), {
      target: { value: "2026-12" },
    });
    fireEvent.change(screen.getByLabelText("From month"), {
      target: { value: "2026-10" },
    });

    expect(await screen.findByText(/Q4 2026/u)).toBeInTheDocument();
    expect(await screen.findByText("Nitrile gloves")).toBeInTheDocument();
    expect(screen.queryByText("Stretch film")).toBeNull();
    expect(screen.queryByText(/Q3 2026/u)).toBeNull();
    expect(mocks.GET).toHaveBeenCalledWith("/savings/events", {
      params: { query: { from: "2026-10-01", to: "2026-12-31" } },
    });
    expect(mocks.GET).toHaveBeenCalledWith("/savings/summary", {
      params: { query: { from: "2026-10-01", to: "2026-12-31" } },
    });
  });

  it("inverted range shows the inline message and sends no request", async () => {
    renderView({ from: "2026-09", to: "2026-07" });

    expect(
      screen.getByText("From month must not be after To month."),
    ).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.queryByText(/Validation error/u)).toBeNull();
    });
    expect(mocks.GET).not.toHaveBeenCalled();
  });
});

describe("savings period helpers", () => {
  it("drops a malformed month from the URL, keeping both keys", () => {
    const validate = Route.options.validateSearch as (
      search: Record<string, unknown>,
    ) => unknown;
    expect(validate({ from: "abc", to: "2026-13" })).toEqual({
      from: undefined,
      to: undefined,
    });
    expect(Object.keys(validate({}) as object)).toEqual(["from", "to"]);
    expect(validate({ from: "2026-07", to: "" })).toEqual({
      from: "2026-07",
      to: "",
    });
  });

  it("defaults to the current quarter in the tenant timezone", () => {
    // 23:30 UTC on 30 September is already 1 October in Auckland.
    const now = new Date("2026-09-30T23:30:00Z");
    expect(currentQuarter(now, "Pacific/Auckland")).toEqual({
      from: "2026-10",
      to: "2026-12",
    });
    expect(currentQuarter(now, "UTC")).toEqual({
      from: "2026-07",
      to: "2026-09",
    });
  });

  it("captions a whole quarter by name and anything else by its months", () => {
    expect(periodCaption({ from: "2026-10", to: "2026-12" })).toBe("Q4 2026");
    expect(periodCaption({ from: "2026-08", to: "2026-08" })).toBe("2026-08");
    expect(periodCaption({ from: "2026-07", to: "2026-11" })).toBe(
      "2026-07 to 2026-11",
    );
  });
});
