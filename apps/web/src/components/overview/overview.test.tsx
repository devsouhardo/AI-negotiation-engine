import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import type { ReactElement } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { components } from "@/api/types";

const mocks = vi.hoisted(() => ({ GET: vi.fn() }));

vi.mock("@/lib/apiClient", () => ({ apiClient: mocks }));

import { OverviewPage } from "@/routes/index";
import { NeedsYou } from "./NeedsYou";
import { RecentActivity } from "./RecentActivity";
import { Kpis } from "./Kpis";

// Components read the tenant timezone through a query; these render them bare.
vi.mock("@/lib/tenantTime", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/tenantTime")>()),
  useTenantTimezone: () => "UTC",
}));

type Approval = components["schemas"]["ApprovalOut"];
type Negotiation = components["schemas"]["NegotiationOut"];
type ReviewItem = components["schemas"]["ReviewItemOut"];
type SavingsSummary = components["schemas"]["SavingsSummary"];
type Opportunity = components["schemas"]["OpportunityOut"];
type Run = components["schemas"]["RunOut"];
type Policy = components["schemas"]["NegotiationPolicyRead"];

const summary: SavingsSummary = {
  identified: "1200.00",
  identified_probable: "300.00",
  asked: "700.00",
  agreed: "500.00",
  realized: "200.00",
  currency: "USD",
  period: { from: "2026-09-01", to: "2026-09-30" },
};

const approval: Approval = {
  allowed_actions: ["approve", "reject"],
  created_at: "2026-09-05T16:20:00Z",
  decided_at: null,
  decided_by: null,
  id: "11111111-1111-7111-8111-111111111111",
  policy_result: {},
  reason: "Approval needed",
  requested_by: "22222222-2222-7222-8222-222222222222",
  risk_tier: "medium",
  status: "pending",
  subject_id: "33333333-3333-7333-8333-333333333333",
  subject_link: {
    route: "/negotiations/$id",
    params: { id: "66666666-6666-7666-8666-666666666666" },
    search: {},
    href: "/negotiations/66666666-6666-7666-8666-666666666666",
  },
  subject_summary: "Meridian gloves negotiation",
  subject_type: "negotiation_message",
  tenant_id: "44444444-4444-7444-8444-444444444444",
  updated_at: "2026-09-05T16:20:00Z",
  why_this_tier: ["Medium risk"],
};

const counter: Negotiation = {
  baseline_price: "0.520",
  canonical_item_id: "55555555-5555-7555-8555-555555555555",
  closed_at: null,
  closed_outcome: null,
  created_at: "2026-09-05T16:20:00Z",
  currency: "USD",
  id: "66666666-6666-7666-8666-666666666666",
  item_name: "Nitrile gloves, medium",
  opportunity_id: null,
  owner_name: "Lena Fischer",
  owner_user_id: "77777777-7777-7777-8777-777777777777",
  reference_price: "0.520",
  risk_tier: "medium",
  round: 2,
  state: "COUNTER",
  supplier_id: "88888888-8888-7888-8888-888888888888",
  supplier_name: "Meridian Supplies",
  target_price: "0.460",
  tenant_id: "99999999-9999-7999-8999-999999999999",
  updated_at: "2026-09-05T16:20:00Z",
  walk_away_price: "0.475",
};

const review: ReviewItem = {
  age_days: 2,
  audience: "buyer",
  created_at: "2026-09-05T16:20:00Z",
  dedupe_key: "pack_unresolved:item:subject",
  id: "aaaaaaaa-aaaa-7aaa-8aaa-aaaaaaaaaaaa",
  kind: "pack_unresolved",
  payload: null,
  reason: "Confirm the pack size",
  resolution: null,
  resolved_at: null,
  resolved_by: null,
  status: "open",
  subject_id: "bbbbbbbb-bbbb-7bbb-8bbb-bbbbbbbbbbbb",
  subject_link: {
    route: "/items/$id",
    params: { id: "eeeeeeee-eeee-7eee-8eee-eeeeeeeeeeee" },
    search: {},
    href: "/items/eeeeeeee-eeee-7eee-8eee-eeeeeeeeeeee",
  },
  subject_summary: "Nitrile gloves pack size",
  subject_type: "item_pack",
  tenant_id: "cccccccc-cccc-7ccc-8ccc-cccccccccccc",
  updated_at: "2026-09-05T16:20:00Z",
};

const opportunity: Opportunity = {
  annual_volume: "120000",
  can_negotiate: true,
  confidence: "verified",
  created_at: "2026-09-05T16:20:00Z",
  currency: "USD",
  dismiss_reason: null,
  id: "dddddddd-dddd-7ddd-8ddd-dddddddddddd",
  identified_savings: "3840.00",
  item: {
    id: "eeeeeeee-eeee-7eee-8eee-eeeeeeeeeeee",
    name: "Nitrile gloves, medium",
  },
  kind: "cheaper_quote",
  last_scanned_at: "2026-09-05T16:20:00Z",
  negotiate_block_reason: null,
  status: "open",
  supplier: {
    id: "ffffffff-ffff-7fff-8fff-ffffffffffff",
    name: "Meridian Supplies",
  },
  title: "Nitrile gloves: Meridian quote",
  updated_at: "2026-09-05T16:20:00Z",
};

const run: Run = {
  actions: [],
  cost_usd: null,
  created_at: "2026-09-05T16:20:00Z",
  duration_ms: 42,
  id: "12121212-1212-7212-8212-121212121212",
  input_tokens: 20,
  kind: "line_classify",
  model: "configured-model",
  output_tokens: 10,
  prompt_name: "line-classifier",
  prompt_version: "1",
  reason: "Classified one quote line",
  request_id: "13131313-1313-7313-8313-131313131313",
  status: "ok",
  subject_id: opportunity.id,
  subject_link: {
    route: "/opportunities",
    params: {},
    search: { id: opportunity.id },
    href: `/opportunities?id=${opportunity.id}`,
  },
  subject_type: "opportunity",
};

const policy: Policy = {
  allow_contract_changes: false,
  allow_volume_commitments: false,
  auto_send_low_risk: true,
  autonomy_level: 1,
  autonomy_options: [],
  base_currency: "USD",
  created_at: "2026-09-01T00:00:00Z",
  id: "14141414-1414-7414-8414-141414141414",
  max_concession_pct: "12",
  medium_requires_approval: true,
  min_supplier_score: 60,
  payment_terms_max_days: 60,
  spend_high_threshold: "25000",
  tenant_id: "44444444-4444-7444-8444-444444444444",
  updated_at: "2026-09-01T00:00:00Z",
};

function page<T>(items: T[]) {
  return { items, limit: 5, offset: 0, total: items.length };
}

function mockDashboard(failOpportunities = false): void {
  mocks.GET.mockImplementation((path: string) => {
    if (path === "/savings/summary") return Promise.resolve({ data: summary });
    if (path === "/opportunities") {
      return failOpportunities
        ? Promise.reject(new Error("Opportunity list unavailable"))
        : Promise.resolve({ data: page([opportunity]) });
    }
    if (path === "/approvals") return Promise.resolve({ data: [approval] });
    if (path === "/negotiations") {
      return Promise.resolve({ data: page([counter]) });
    }
    if (path === "/review") return Promise.resolve({ data: [review] });
    if (path === "/activity/runs") {
      return Promise.resolve({ data: page([run]) });
    }
    if (path === "/policy") return Promise.resolve({ data: policy });
    return Promise.resolve({ data: [] });
  });
}

function renderWithQuery(ui: ReactElement) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={queryClient}>{ui}</QueryClientProvider>,
  );
}

describe("overview dashboard", () => {
  beforeEach(() => {
    mocks.GET.mockReset();
  });

  it("an unconvertible stage reads unavailable with its reason, never 0", () => {
    render(
      <Kpis
        summary={{
          ...summary,
          identified: null,
          agreed: null,
          realized: "0",
          currency: "ZZZ",
          unavailable: {
            identified: "no FX rate converts every amount into ZZZ",
            agreed: "no FX rate converts every amount into ZZZ",
          },
        }}
      />,
    );

    expect(screen.getByTestId("kpi-value-identified")).toHaveTextContent(
      "Unavailable",
    );
    expect(screen.getByTestId("kpi-value-identified")).toHaveAttribute(
      "title",
      "no FX rate converts every amount into ZZZ",
    );
    expect(screen.getByTestId("kpi-value-agreed")).toHaveTextContent(
      "Unavailable",
    );
    expect(screen.getByTestId("kpi-value-realized")).toHaveTextContent("0");
  });

  it("renders four KPIs from summary without summing", () => {
    render(<Kpis summary={summary} />);

    expect(screen.getByTestId("kpi-value-identified")).toHaveTextContent(
      "1,200.00",
    );
    expect(screen.getByTestId("kpi-value-probable")).toHaveTextContent(
      "300.00",
    );
    expect(screen.getByTestId("kpi-value-identified")).not.toHaveTextContent(
      "1,500.00",
    );
    expect(screen.getByTestId("kpi-value-asked")).toHaveTextContent("700.00");
    expect(screen.getByTestId("kpi-value-agreed")).toHaveTextContent("500.00");
    expect(screen.getByTestId("kpi-value-realized")).toHaveTextContent(
      "200.00",
    );
    expect(screen.getByText("verified + probable, /yr")).toBeInTheDocument();
    expect(screen.getByText("in active negotiations")).toBeInTheDocument();
    expect(
      screen.getByText("supplier confirmed in writing"),
    ).toBeInTheDocument();
    expect(screen.getByText("proven by later invoices")).toBeInTheDocument();
  });

  it("needs-you rows by type with links", () => {
    render(
      <NeedsYou
        approvals={[approval]}
        counters={[counter]}
        reviews={[review]}
      />,
    );

    expect(
      screen.getByTestId(`needs-you-approval-${approval.id}`),
    ).toHaveAttribute(
      "href",
      "/negotiations/66666666-6666-7666-8666-666666666666",
    );
    expect(
      screen.getByTestId(`needs-you-counter-${counter.id}`),
    ).toHaveAttribute("href", `/negotiations/${counter.id}`);
    expect(screen.getByTestId(`needs-you-review-${review.id}`)).toHaveAttribute(
      "href",
      "/items/eeeeeeee-eeee-7eee-8eee-eeeeeeeeeeee",
    );
    expect(
      screen.getByText("Approve: Meridian gloves negotiation"),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Meridian Supplies countered on Nitrile gloves, medium"),
    ).toBeInTheDocument();
    expect(
      screen.getByTestId(`needs-you-review-${review.id}`),
    ).toHaveTextContent("Nitrile gloves pack size");
  });

  it("needs-you caps each group, names the requester and shows the review reason (#612)", () => {
    const many = <T extends { id: string }>(row: T): T[] =>
      Array.from({ length: 7 }, (_, index) => ({
        ...row,
        id: `${row.id.slice(0, -1)}${String(index)}`,
      }));
    render(
      <NeedsYou
        approvals={many(approval)}
        counters={many(counter)}
        reviews={many(review)}
        members={[
          {
            user: {
              id: approval.requested_by,
              name: "Priya Buyer",
              email: "priya@example.com",
            },
          },
        ]}
      />,
    );

    expect(screen.getAllByTestId(/^needs-you-approval-/)).toHaveLength(5);
    expect(screen.getAllByTestId(/^needs-you-counter-/)).toHaveLength(5);
    expect(screen.getAllByTestId(/^needs-you-review-/)).toHaveLength(5);
    expect(screen.getByText("View all 7 approvals")).toHaveAttribute(
      "href",
      "/approvals",
    );
    expect(screen.getByText("View all 7 counters")).toHaveAttribute(
      "href",
      "/negotiations",
    );
    expect(screen.getByText("View all 7 review items")).toHaveAttribute(
      "href",
      "/review",
    );
    expect(screen.getAllByText("Priya Buyer")).toHaveLength(5);
    expect(screen.queryByText(approval.requested_by)).not.toBeInTheDocument();
    const reviewRow = screen.getAllByTestId(/^needs-you-review-/)[0];
    expect(reviewRow).toHaveTextContent("Pack unresolved");
    expect(reviewRow).toHaveTextContent("Confirm the pack size");
  });

  it("subject links come from the API and fall back to their list (#589)", () => {
    render(
      <NeedsYou
        approvals={[{ ...approval, subject_link: null }]}
        counters={[]}
        reviews={[{ ...review, subject_link: null }]}
      />,
    );
    expect(
      screen.getByTestId(`needs-you-approval-${approval.id}`),
    ).toHaveAttribute("href", "/approvals");
    expect(screen.getByTestId(`needs-you-review-${review.id}`)).toHaveAttribute(
      "href",
      "/review",
    );
  });

  it("activity rows render the API subject link (#589)", () => {
    render(
      <RecentActivity runs={[run, { ...run, id: "r2", subject_link: null }]} />,
    );
    expect(screen.getByTestId(`activity-run-${run.id}`)).toHaveAttribute(
      "href",
      `/opportunities?id=${opportunity.id}`,
    );
    expect(screen.getByTestId("activity-run-r2")).toHaveAttribute(
      "href",
      "/activity",
    );
  });

  it("block-level error state does not blank other blocks", async () => {
    mockDashboard(true);
    renderWithQuery(<OverviewPage />);

    expect(
      await screen.findByText("Opportunity list unavailable"),
    ).toHaveAttribute("role", "alert");
    expect(screen.getByTestId("kpi-value-identified")).toHaveTextContent(
      "1,200.00",
    );
    expect(
      screen.getByTestId(`needs-you-approval-${approval.id}`),
    ).toBeInTheDocument();
    expect(screen.getByTestId(`activity-run-${run.id}`)).toBeInTheDocument();
    await waitFor(() => {
      expect(mocks.GET).toHaveBeenCalled();
    });
  });
});
