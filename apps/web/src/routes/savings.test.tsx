import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { useState } from "react";
import type { ReactElement, ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { SavingsPeriodSelection } from "@/components/savings/PeriodPicker";
import { currentQuarter, nothingIn, periodCaption, periodPresets } from "@/lib/savingsPeriod";

const mocks = vi.hoisted(() => ({ GET: vi.fn(), download: vi.fn() }));

vi.mock("@/lib/apiClient", () => ({ apiClient: { GET: mocks.GET } }));
vi.mock("@/lib/download", () => ({ downloadFromApi: mocks.download }));
vi.mock("@tanstack/react-router", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@tanstack/react-router")>()),
  Link: ({ to, children, className }: { to: string; children: ReactNode; className?: string }) => (
    <a href={to} className={className}>
      {children}
    </a>
  ),
}));

import { Route, SavingsView } from "./savings";

type Query = { from?: string; to?: string };

const SE_77 = "11111111-1111-7111-8111-111111111111";
const GLOVES = "22222222-2222-7222-8222-222222222222";
// 2026-10-12: this quarter is Q4, last quarter Q3.
const PRESETS = periodPresets(new Date("2026-10-12T12:00:00Z"), "UTC");

function summary(query: Query, realized: string, otherPeriods = 0): object {
  const count = realized === "0" ? 0 : 1;
  return {
    identified: realized,
    identified_probable: "0",
    asked: realized,
    agreed: realized,
    realized,
    currency: "USD",
    period: { from: query.from ?? null, to: query.to ?? null },
    counts: { identified: count, asked: count, agreed: count, realized: count },
    other_periods: otherPeriods,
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
    found_price: null,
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
    approved_by: null,
    evidence: [],
  };
}

function Harness({ initial }: { initial: SavingsPeriodSelection }): ReactElement {
  const [period, setPeriod] = useState(initial);
  return <SavingsView period={period} presets={PRESETS} timezone="UTC" onPeriodChange={setPeriod} />;
}

function renderView(initial: SavingsPeriodSelection): QueryClient {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={queryClient}>
      <Harness initial={initial} />
    </QueryClientProvider>,
  );
  return queryClient;
}

function events(): HTMLElement {
  return screen.getByTestId("savings-events-table");
}

describe("savings period", () => {
  beforeEach(() => {
    mocks.GET.mockReset();
    mocks.download.mockReset();
    mocks.GET.mockImplementation((path: string, init?: { params?: { query?: Query } }) => {
      const query = init?.params?.query ?? {};
      const q3 = query.from === "2026-07-01";
      if (path === "/savings/summary") {
        return Promise.resolve({ data: summary(query, q3 ? "1632" : "0") });
      }
      if (path === "/savings/events") {
        return Promise.resolve({
          data: q3 ? [event(SE_77, "Stretch film")] : [event(GLOVES, "Nitrile gloves")],
        });
      }
      throw new Error(`Unexpected GET ${path}`);
    });
  });

  it("caption, figures and events follow the selected period", async () => {
    renderView({ from: "2026-07", to: "2026-09" });

    expect(await screen.findByText(/USD a year · Jul to Sep 2026/u)).toBeInTheDocument();
    expect(await within(await screen.findByTestId("savings-events-table")).findByText("Stretch film")).toBeVisible();
    expect(mocks.GET).toHaveBeenCalledWith("/savings/events", {
      params: { query: { from: "2026-07-01", to: "2026-09-30" } },
    });

    fireEvent.change(screen.getByLabelText("To month"), { target: { value: "2026-12" } });
    fireEvent.change(screen.getByLabelText("From month"), { target: { value: "2026-10" } });

    expect(await screen.findByText(/USD a year · Oct to Dec 2026/u)).toBeInTheDocument();
    expect(await within(events()).findByText("Nitrile gloves")).toBeVisible();
    expect(within(events()).queryByText("Stretch film")).toBeNull();
    expect(mocks.GET).toHaveBeenCalledWith("/savings/summary", {
      params: { query: { from: "2026-10-01", to: "2026-12-31" } },
    });
  });

  it("a preset picks its months and shows as pressed", async () => {
    renderView({ from: "2026-07", to: "2026-09" });

    expect(screen.getByRole("button", { name: "Last quarter" })).toHaveAttribute("aria-pressed", "true");
    fireEvent.click(screen.getByRole("button", { name: "This year" }));

    expect(screen.getByLabelText("From month")).toHaveValue("2026-01");
    expect(screen.getByLabelText("To month")).toHaveValue("2026-12");
    expect(screen.getByRole("button", { name: "This year" })).toHaveAttribute("aria-pressed", "true");
    await waitFor(() => {
      expect(mocks.GET).toHaveBeenCalledWith("/savings/summary", {
        params: { query: { from: "2026-01-01", to: "2026-12-31" } },
      });
    });
  });

  it("a backwards period errors on the field and sends no request", async () => {
    renderView({ from: "2026-09", to: "2026-07" });

    expect(screen.getByText("Pick a From month on or before the To month.")).toBeInTheDocument();
    expect(screen.getByLabelText("From month")).toHaveAttribute("aria-invalid", "true");
    await waitFor(() => {
      expect(screen.queryByText(/Validation error/u)).toBeNull();
    });
    expect(mocks.GET).not.toHaveBeenCalled();
  });

  it("turning a period backwards keeps the figures and list already shown", async () => {
    renderView({ from: "2026-07", to: "2026-09" });
    expect(await within(await screen.findByTestId("savings-events-table")).findByText("Stretch film")).toBeVisible();
    const calls = mocks.GET.mock.calls.length;

    fireEvent.change(screen.getByLabelText("From month"), { target: { value: "2026-11" } });

    expect(screen.getByText("Pick a From month on or before the To month.")).toBeInTheDocument();
    expect(within(events()).getByText("Stretch film")).toBeVisible();
    expect(screen.getByText(/USD a year · Jul to Sep 2026/u)).toBeInTheDocument();
    expect(screen.getByTestId("savings-stage-realized-amount")).toHaveTextContent("1,632.00");
    expect(mocks.GET.mock.calls.length).toBe(calls);
  });

  it("a first day shows the four stages at 0.00 and points to opportunities", async () => {
    mocks.GET.mockImplementation((path: string, init?: { params?: { query?: Query } }) =>
      Promise.resolve({ data: path === "/savings/summary" ? summary(init?.params?.query ?? {}, "0") : [] }),
    );
    renderView({ from: "2026-10", to: "2026-12" });

    expect(await screen.findByText("No savings yet.")).toBeInTheDocument();
    expect(screen.getByText(/A saving starts when APRON verifies an opportunity/u)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "See opportunities" })).toHaveAttribute("href", "/opportunities");
    expect(screen.getByTestId("savings-stage-realized-amount")).toHaveTextContent("0.00");
  });

  it("a period with nothing in it says how many savings fall elsewhere", async () => {
    mocks.GET.mockImplementation((path: string, init?: { params?: { query?: Query } }) =>
      Promise.resolve({ data: path === "/savings/summary" ? summary(init?.params?.query ?? {}, "0", 3) : [] }),
    );
    renderView({ from: "2026-01", to: "2026-03" });

    expect(await screen.findByText("Nothing between Jan and Mar 2026.")).toBeInTheDocument();
    expect(screen.getByText("3 savings fall in other periods.")).toBeInTheDocument();
    fireEvent.click(within(screen.getByTestId("savings-empty")).getByRole("button", { name: "This quarter" }));
    expect(screen.getByLabelText("From month")).toHaveValue("2026-10");
    expect(screen.getByLabelText("To month")).toHaveValue("2026-12");
  });

  it("a failed refresh keeps the figures and says when they loaded", async () => {
    const queryClient = renderView({ from: "2026-07", to: "2026-09" });
    expect(await within(await screen.findByTestId("savings-events-table")).findByText("Stretch film")).toBeVisible();

    mocks.GET.mockImplementation(() => Promise.reject(new TypeError("Failed to fetch")));
    await act(async () => {
      await queryClient.refetchQueries();
    });

    expect(
      await screen.findByText(/Couldn't refresh savings: no answer from the server\. Showing what loaded at \d\d:\d\d\./u),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
    expect(within(events()).getByText("Stretch film")).toBeVisible();
    expect(screen.getByTestId("savings-stage-realized-amount")).toHaveTextContent("1,632.00");
  });

  it("a failed export says so next to the button", async () => {
    mocks.download.mockRejectedValue(new Error("Download failed with 500"));
    renderView({ from: "2026-07", to: "2026-09" });
    await screen.findByText(/USD a year · Jul to Sep 2026/u);

    fireEvent.click(screen.getByRole("button", { name: "Export CSV" }));

    expect(await screen.findByText("Couldn't export the savings list. Try again.")).toBeInTheDocument();
    expect(mocks.download).toHaveBeenCalledWith(
      "/savings/events.csv?from=2026-07-01&to=2026-09-30",
      "savings-events.csv",
    );
  });
});

describe("savings period helpers", () => {
  it("drops a malformed month from the URL, keeping both keys", () => {
    const validate = Route.options.validateSearch as (search: Record<string, unknown>) => unknown;
    expect(validate({ from: "abc", to: "2026-13" })).toEqual({ from: undefined, to: undefined });
    expect(Object.keys(validate({}) as object)).toEqual(["from", "to"]);
    expect(validate({ from: "2026-07", to: "" })).toEqual({ from: "2026-07", to: "" });
  });

  it("defaults to the current quarter in the tenant timezone", () => {
    // 23:30 UTC on 30 September is already 1 October in Auckland.
    const now = new Date("2026-09-30T23:30:00Z");
    expect(currentQuarter(now, "Pacific/Auckland")).toEqual({ from: "2026-10", to: "2026-12" });
    expect(currentQuarter(now, "UTC")).toEqual({ from: "2026-07", to: "2026-09" });
  });

  it("presets: last quarter crosses into the previous year in January", () => {
    expect(periodPresets(new Date("2026-01-15T12:00:00Z"), "UTC").map((preset) => preset.period)).toEqual([
      { from: "2025-10", to: "2025-12" },
      { from: "2026-01", to: "2026-03" },
      { from: "2026-01", to: "2026-12" },
    ]);
  });

  it("captions a period by its months", () => {
    expect(periodCaption({ from: "2026-10", to: "2026-12" })).toBe("Oct to Dec 2026");
    expect(periodCaption({ from: "2026-08", to: "2026-08" })).toBe("Aug 2026");
    expect(periodCaption({ from: "2025-11", to: "2026-02" })).toBe("Nov 2025 to Feb 2026");
    expect(periodCaption({ from: "", to: "" })).toBe("all time");
    expect(nothingIn({ from: "2026-01", to: "2026-03" })).toBe("Nothing between Jan and Mar 2026.");
    expect(nothingIn({ from: "2026-08", to: "2026-08" })).toBe("Nothing in Aug 2026.");
  });
});
