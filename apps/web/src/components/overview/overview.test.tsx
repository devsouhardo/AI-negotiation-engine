import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { ReactElement } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { components } from "@/api/types";
import { testRouter, withRouter } from "@/test/router";

const mocks = vi.hoisted(() => ({ GET: vi.fn() }));

vi.mock("@/lib/apiClient", () => ({ apiClient: mocks }));

// Components read the tenant timezone through a query; these render them bare.
vi.mock("@/lib/tenantTime", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/tenantTime")>()),
  useTenantTimezone: () => "UTC",
}));

import { OverviewPage } from "@/routes/index";
import { AlsoNeedsYou } from "./AlsoNeedsYou";
import { DealRow } from "./DealsInMotion";
import { ageLabel, dealLink, dealSentence, trackNodes } from "./deals";
import type { Deal } from "./deals";
import { pipelineSteps } from "./FilesWorking";
import { Kpis } from "./Kpis";

type Approval = components["schemas"]["ApprovalOut"];
type ReviewItem = components["schemas"]["ReviewItemOut"];
type SavingsSummary = components["schemas"]["SavingsSummary"];

const NOW = Date.parse("2026-10-11T12:00:00Z");

const summary: SavingsSummary = {
  identified: "6872.04",
  identified_probable: "300.00",
  asked: "3072.00",
  agreed: "1632.00",
  realized: "1632.00",
  currency: "USD",
  period: { from: "2026-10-01", to: "2026-10-31" },
  counts: { identified: 3, asked: 2, agreed: 1, realized: 1 },
  other_periods: 0,
};

function deal(overrides: Partial<Deal> & Pick<Deal, "event" | "stage" | "state" | "action">): Deal {
  return {
    key: `deal:${overrides.event}`,
    since: "2026-10-11T10:00:00Z",
    item_name: "Stretch film 500mm x 300m 17mu",
    supplier_name: "Bluepeak Logistics",
    currency: "USD",
    ...overrides,
  };
}

const decide = deal({
  stage: "approve",
  state: "waiting_on_you",
  event: "decision_needed",
  action: "decide",
  round: 1,
  target_price: "4.55",
  approval_id: "a1",
  negotiation_id: "n1",
});

const review: ReviewItem = {
  age_days: 0,
  audience: "buyer",
  created_at: "2026-10-11T10:00:00Z",
  dedupe_key: "sender:doc",
  id: "r1",
  kind: "sender_mismatch",
  names: {
    supplier_name: null,
    item_name: null,
    base_unit: null,
    sender_address: null,
    pack_name: null,
    proposed_units: null,
    quote_text: null,
    quote_reference: null,
  },
  payload: null,
  reason: "Sender domain is not on file",
  resolution: null,
  resolved_at: null,
  resolved_by: null,
  status: "open",
  subject_id: "doc1",
  subject_link: null,
  subject_summary: "Invoice from Apex Packaging",
  subject_type: "document",
  tenant_id: "t1",
  updated_at: "2026-10-11T10:00:00Z",
};

const purchaseApproval: Approval = {
  action: "send_ask",
  agreed_from: null,
  allowed_actions: ["approve", "reject"],
  created_at: "2026-10-11T10:00:00Z",
  decided_at: null,
  decided_by: null,
  decided_by_name: null,
  id: "po1",
  policy_result: {},
  reason: "Spend above threshold",
  requested_by: "u2",
  requested_by_name: "Priya Buyer",
  risk_tier: "high",
  status: "pending",
  subject_id: "order1",
  subject_link: null,
  subject_summary: null,
  subject_type: "purchase_order",
  tenant_id: "t1",
  updated_at: "2026-10-11T10:00:00Z",
  why_this_tier: [],
};

function mockApi(responses: Record<string, unknown>): void {
  mocks.GET.mockImplementation((path: string) =>
    path in responses
      ? Promise.resolve({ data: responses[path] })
      : Promise.reject(new Error(`${path} unavailable`)),
  );
}

function renderWithQuery(ui: ReactElement) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(withRouter(<QueryClientProvider client={queryClient}>{ui}</QueryClientProvider>));
}

// Home reads the md breakpoint through matchMedia, which jsdom lacks.
function setWide(wide: boolean): void {
  Object.defineProperty(window, "matchMedia", {
    configurable: true,
    value: (media: string) => ({ matches: wide, media, addEventListener() {}, removeEventListener() {} }),
  });
}

describe("deal wording and links", () => {
  it("draws every stage before the deal's as done and its own as current", () => {
    expect(trackNodes("negotiate")).toEqual(["done", "done", "done", "current", "todo", "todo"]);
    expect(trackNodes("prove")).toEqual(["done", "done", "done", "done", "done", "current"]);
  });

  it("formats the API's numbers into the sentence without computing any", () => {
    expect(dealSentence(decide).headline).toBe("Your decision: ask 4.550/unit");
    expect(
      dealSentence(
        deal({
          stage: "find",
          state: "ready",
          event: "saving_found",
          action: "start_negotiation",
          identified_savings: "3800.04",
          confidence: "verified",
        }),
      ).headline,
    ).toBe("Saves 3,800.04 USD/yr, verified");
    expect(
      dealSentence(
        deal({
          stage: "check",
          state: "waiting_on_you",
          event: "pack_unknown",
          action: "answer_question",
          pack_name: "case",
          units_per_pack: "1000.000000",
        }),
      ),
    ).toEqual({ headline: "Is 1 case 1,000 each?", detail: "pack size blocks the comparison" });
    expect(
      dealSentence(
        deal({
          stage: "prove",
          state: "issue",
          event: "price_not_honoured",
          action: "review_issue",
          agreed_price: "4.680000",
          invoiced_price: "4.850000",
        }),
      ).headline,
    ).toBe("Invoiced 4.850, you agreed 4.680");
    expect(
      dealSentence(
        deal({
          stage: "prove",
          state: "done",
          event: "realized",
          action: "view_savings",
          realized_savings: "1632.00",
          invoice_count: 3,
        }),
      ),
    ).toEqual({ headline: "1,632.00 USD realized", detail: "3 invoices matched the agreed price" });
  });

  it("an unverified saving shows no number", () => {
    const sentence = dealSentence(
      deal({ stage: "find", state: "ready", event: "saving_found", action: "start_negotiation" }),
    );
    expect(sentence.headline).toBe("A possible saving, not yet verified");
  });

  it("each action opens the screen that moves the deal", () => {
    expect(dealLink(decide)).toEqual({
      label: "Decide",
      link: { to: "/negotiations/$id", params: { id: "n1" } },
      variant: "need",
    });
    expect(
      dealLink(
        deal({
          stage: "check",
          state: "waiting_on_you",
          event: "pack_unknown",
          action: "answer_question",
          review_item_id: "q1",
        }),
      ).link,
    ).toEqual({ to: "/review", search: { id: "q1" } });
    expect(
      dealLink(
        deal({
          stage: "find",
          state: "ready",
          event: "saving_found",
          action: "start_negotiation",
          opportunity_id: "o1",
        }),
      ),
    ).toEqual({
      label: "Start negotiation",
      link: { to: "/opportunities", search: { id: "o1" } },
      variant: "primary",
    });
  });

  it("time in stage reads in minutes, hours, then days", () => {
    expect(ageLabel("2026-10-11T11:59:40Z", NOW)).toBe("just now");
    expect(ageLabel("2026-10-11T11:15:00Z", NOW)).toBe("45 min");
    expect(ageLabel("2026-10-11T10:00:00Z", NOW)).toBe("2 h");
    expect(ageLabel("2026-10-10T11:00:00Z", NOW)).toBe("1 day");
    expect(ageLabel("2026-10-08T12:00:00Z", NOW)).toBe("3 days");
  });
});

describe("deal row", () => {
  it("rings the current node by who acts and links the one button", () => {
    render(
      withRouter(
        <ul>
          <DealRow deal={decide} now={NOW} />
        </ul>,
      ),
    );

    const track = screen.getByRole("img", { name: "Approve, waiting on you" });
    const nodes = Array.from(track.querySelectorAll("[data-node]")).map((node) =>
      node.getAttribute("data-node"),
    );
    expect(nodes).toEqual(["done", "done", "done", "done", "current", "todo"]);
    expect(track.querySelector('[data-node="current"] > span:last-child')).toHaveClass("border-need");
    expect(screen.getByText("Bluepeak Logistics · round 1")).toBeInTheDocument();
    expect(screen.getByText("waiting on you · 2 h")).toBeInTheDocument();
    expect(screen.getByTestId("needs-you-approval-a1")).toHaveAttribute("href", "/negotiations/n1");
  });

  it("a done deal is green and shows no age", () => {
    render(
      withRouter(
        <ul>
          <DealRow
            deal={deal({
              stage: "prove",
              state: "done",
              event: "realized",
              action: "view_savings",
              realized_savings: "1632.00",
              invoice_count: 1,
            })}
            now={NOW}
          />
        </ul>,
      ),
    );

    expect(screen.getByText("1,632.00 USD realized")).toHaveClass("text-ok");
    expect(screen.getByText("1 invoice matched the agreed price")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Savings" })).toHaveAttribute("href", "/savings");
  });
});

describe("savings stages strip", () => {
  it("shows the four stages from the summary without summing them", () => {
    render(<Kpis summary={summary} />);

    expect(screen.getByTestId("kpi-value-identified")).toHaveTextContent("6,872.04");
    expect(screen.getByTestId("kpi-value-probable")).toHaveTextContent("300.00");
    expect(screen.getByTestId("kpi-value-asked")).toHaveTextContent("3,072.00");
    expect(screen.getByTestId("kpi-value-agreed")).toHaveTextContent("1,632.00");
    expect(screen.getByTestId("kpi-value-realized")).toHaveTextContent("1,632.00");
    expect(screen.getByText("in open negotiations")).toBeInTheDocument();
    expect(screen.getByText("proven by later invoices")).toBeInTheDocument();
  });

  it("an unconvertible stage reads unavailable with its reason, never 0", () => {
    const reason = "no FX rate converts every amount into ZZZ";
    render(
      <Kpis
        summary={{ ...summary, identified: null, currency: "ZZZ", unavailable: { identified: reason } }}
      />,
    );

    expect(screen.getByTestId("kpi-value-identified")).toHaveTextContent("Unavailable");
    expect(screen.getByTestId("kpi-value-identified")).toHaveAttribute("title", reason);
    expect(screen.getByText(reason)).toBeInTheDocument();
  });
});

describe("also needs you and files working", () => {
  it("tags held documents and other approvals, each with a button that navigates in place", async () => {
    const router = testRouter();
    render(withRouter(<AlsoNeedsYou reviews={[review]} approvals={[purchaseApproval]} />, router));

    expect(screen.getByRole("heading", { name: "Also needs you 2" })).toBeInTheDocument();
    expect(screen.getByText("Held")).toBeInTheDocument();
    expect(screen.getByTestId("needs-you-review-r1")).toHaveAttribute("href", "/review?id=r1");
    expect(screen.getByTestId("needs-you-approval-po1")).toHaveAttribute("href", "/approvals");

    // A router Link moves the app's history; a plain <a href> would reload the page.
    fireEvent.click(screen.getByTestId("needs-you-review-r1"));
    await waitFor(() => {
      expect(router.state.location.href).toBe("/review?id=r1");
    });
  });

  it("maps each pipeline stage's status to one track segment", () => {
    expect(
      pipelineSteps({
        pipeline: { parse: { status: "done" }, sender_check: "done", classify: { status: "running" } },
      }),
    ).toEqual(["done", "done", "current", "todo", "todo"]);
    expect(pipelineSteps({})).toEqual(["todo", "todo", "todo", "todo", "todo"]);
  });
});

describe("home page", () => {
  beforeEach(() => {
    mocks.GET.mockReset();
    setWide(true);
  });

  it("a first-day tenant sees stage 1 lit and what unlocks the others", async () => {
    mockApi({
      "/savings/summary": { ...summary, identified: "0", asked: "0", agreed: "0", realized: "0" },
      "/home/deals": [],
      "/approvals": [],
      "/review": [],
      "/documents/counts": { total: 0, working: 0, needs_you: 0, held: 0, failed: 0, done: 0 },
      "/documents": { items: [], total: 0, limit: 4, offset: 0 },
    });
    renderWithQuery(<OverviewPage />);

    const steps = await screen.findByRole("list");
    expect(within(steps).getByText("Start here")).toBeInTheDocument();
    expect(within(steps).getByRole("link", { name: "Add documents" })).toHaveAttribute(
      "href",
      "/documents/upload",
    );
    expect(
      within(steps).getByText("Unlocks with 2 quotes for one item, or a PO history as baseline."),
    ).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Deals in motion" })).not.toBeInTheDocument();
  });

  it("lists deals and leaves what a deal already shows out of Also needs you", async () => {
    const pendingAsk: Approval = { ...purchaseApproval, id: "a1", subject_type: "negotiation_message" };
    mockApi({
      "/savings/summary": summary,
      "/home/deals": [decide],
      "/approvals": [pendingAsk, purchaseApproval],
      "/review": [review],
      "/documents/counts": { total: 9, working: 0, needs_you: 0, held: 1, failed: 0, done: 8 },
      "/documents": { items: [], total: 0, limit: 4, offset: 0 },
    });
    renderWithQuery(<OverviewPage />);

    expect(await screen.findByText("Your decision: ask 4.550/unit")).toBeInTheDocument();
    expect(await screen.findByRole("heading", { name: "Also needs you 2" })).toBeInTheDocument();
    expect(screen.getAllByTestId("needs-you-approval-a1")).toHaveLength(1);
  });

  it("a phone reads one Needs you list first, as in the phone mock", async () => {
    setWide(false);
    const answer = deal({
      key: "deal:answer",
      stage: "check",
      state: "waiting_on_you",
      event: "pack_unknown",
      action: "answer_question",
      review_item_id: "q1",
      supplier_name: "Crestline Distribution",
    });
    const ready = deal({
      stage: "find",
      state: "ready",
      event: "saving_found",
      action: "start_negotiation",
      opportunity_id: "o1",
    });
    mockApi({
      "/savings/summary": summary,
      "/home/deals": [decide, ready, answer],
      "/approvals": [{ ...purchaseApproval, id: "a1", subject_type: "negotiation_message" }, purchaseApproval],
      "/review": [review],
      "/documents/counts": { total: 9, working: 0, needs_you: 0, held: 1, failed: 0, done: 8 },
      "/documents": { items: [], total: 0, limit: 4, offset: 0 },
    });
    renderWithQuery(<OverviewPage />);

    // Deals waiting on you in the API's order, then the approvals and questions no deal shows.
    const needsYou = await screen.findByRole("region", { name: "Needs you 4" });
    expect(within(needsYou).getAllByRole("listitem").map((card) => card.textContent)).toEqual([
      "DecideYour decision: ask 4.550/unitStretch film 500mm x 300m 17mu · Bluepeak LogisticsDecide",
      "AnswerHow many units are in one pack?Stretch film 500mm x 300m 17mu · Crestline DistributionAnswer",
      "DecideApprove: a purchase orderDecide",
      "HeldIs this email really from the supplier it names?Review",
    ]);
    expect(screen.getAllByTestId("needs-you-approval-a1")).toHaveLength(1);
    expect(screen.getByTestId("needs-you-approval-a1")).toHaveAttribute("href", "/negotiations/n1");

    // Then files, the deals that do not wait on you, and the savings stages.
    await screen.findByRole("heading", { name: "Files working 0" });
    expect(screen.getAllByRole("heading").map((heading) => heading.textContent)).toEqual([
      "Home",
      "Needs you 4",
      "Files working 0",
      "Deals in motion",
      "Savings KPIs",
    ]);
    expect(screen.getByTestId("deal-action-deal:saving_found")).toHaveTextContent("Start negotiation");
    expect(screen.queryByRole("heading", { name: /Also needs you/ })).not.toBeInTheDocument();
  });

  it("a failed block says so with a retry and leaves the others standing", async () => {
    mockApi({
      "/savings/summary": summary,
      "/approvals": [],
      "/review": [],
      "/documents/counts": { total: 3, working: 0, needs_you: 0, held: 0, failed: 0, done: 3 },
      "/documents": { items: [], total: 0, limit: 4, offset: 0 },
    });
    renderWithQuery(<OverviewPage />);

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("/home/deals unavailable");
    expect(within(alert).getByRole("button", { name: "Try again" })).toBeInTheDocument();
    expect(screen.getByTestId("kpi-value-identified")).toHaveTextContent("6,872.04");
  });
});
