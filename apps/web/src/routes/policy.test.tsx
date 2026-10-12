import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { components } from "@/api/types";

const mocks = vi.hoisted(() => ({ GET: vi.fn(), POST: vi.fn(), PUT: vi.fn(), role: "admin" }));

vi.mock("@/lib/apiClient", () => ({ apiClient: { GET: mocks.GET, POST: mocks.POST, PUT: mocks.PUT } }));
vi.mock("@/lib/auth", () => ({
  useRole: () => mocks.role,
  isAdmin: (role: string | undefined) => role === "admin",
}));
vi.mock("@tanstack/react-router", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@tanstack/react-router")>()),
  Link: ({ to, params, children }: { to: string; params?: { id: string }; children: ReactNode }) => (
    <a href={to.replace("$id", params?.id ?? "")}>{children}</a>
  ),
}));

import { PolicyPage } from "./policy";

type Policy = components["schemas"]["NegotiationPolicyRead"];
type PolicyUpdate = components["schemas"]["NegotiationPolicyUpdate"];

const policy: Policy = {
  allow_contract_changes: false,
  allow_volume_commitments: false,
  auto_send_low_risk: false,
  autonomy_level: 1,
  base_currency: "USD",
  autonomy_options: [
    { level: 0, label: "Copilot: the system only recommends", enabled: true, reason: null },
    { level: 1, label: "Draft: AI drafts, a human sends", enabled: true, reason: null },
    { level: 2, label: "Bounded execution: low-risk asks auto-send", enabled: true, reason: null },
    { level: 3, label: "Bounded negotiation: may also draft the next round", enabled: false, reason: "gates_not_passed" },
    { level: 4, label: "Autonomous: not available in this release", enabled: false, reason: "level_4_not_in_release" },
  ],
  created_at: "2026-09-01T00:00:00Z",
  id: "policy-1",
  max_concession_pct: "12.00",
  medium_requires_approval: true,
  min_supplier_score: 60,
  payment_terms_max_days: 60,
  spend_high_threshold: "25000.00",
  tenant_id: "tenant-1",
  updated_at: "2026-09-01T00:00:00Z",
};

function impact(body: PolicyUpdate): object[] {
  const tight = body.max_concession_pct === "5";
  return [
    {
      concession_pct: "6.19",
      item_name: "Stretch film 500mm x 300m 17mu",
      negotiation_id: "neg-1",
      ok: !tight,
      reference_price: "4.85",
      state: "ASK_DRAFTED",
      supplier_name: "Bluepeak Logistics",
      target_price: "4.55",
      violations: tight ? [{ code: "concession_exceeds_limit", detail: "x", actual: "6.19", limit: "5.00" }] : [],
    },
  ];
}

function renderPage(): QueryClient {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={queryClient}>
      <PolicyPage />
    </QueryClientProvider>,
  );
  return queryClient;
}

async function lowerConcessionTo5(): Promise<void> {
  fireEvent.change(await screen.findByLabelText(/max price concession ask/iu), { target: { value: "5" } });
}

describe("policy page", () => {
  beforeEach(() => {
    mocks.role = "admin";
    for (const mock of [mocks.GET, mocks.POST, mocks.PUT]) mock.mockReset();
    mocks.GET.mockImplementation((path: string) => {
      if (path === "/policy") return Promise.resolve({ data: policy });
      if (path === "/settings/display") return Promise.resolve({ data: { timezone: "UTC" } });
      throw new Error(`Unexpected GET ${path}`);
    });
    mocks.POST.mockImplementation((_path: string, init: { body: PolicyUpdate }) =>
      Promise.resolve({ data: impact(init.body) }),
    );
  });

  it("an edited limit is named at the top and Discard puts it back", async () => {
    renderPage();
    await lowerConcessionTo5();

    expect(screen.getByText("1 change not saved")).toBeInTheDocument();
    expect(screen.getByTestId("policy-limit-max_concession_pct")).toHaveTextContent("5% was 12%");

    fireEvent.click(screen.getByRole("button", { name: "Discard" }));

    expect(screen.queryByText(/not saved/u)).toBeNull();
    expect(screen.getByLabelText(/max price concession ask/iu)).toHaveValue("12");
  });

  it("effect on open drafts is checked against the unsaved limits as a limit moves", async () => {
    renderPage();
    expect(await screen.findByTestId("draft-impact-neg-1")).toHaveTextContent("passes");

    await lowerConcessionTo5();

    await waitFor(() => {
      expect(screen.getByTestId("draft-impact-neg-1")).toHaveTextContent("would fail: above the 5% limit");
    });
    expect(mocks.POST).toHaveBeenLastCalledWith("/policy/dry-run", {
      body: expect.objectContaining({ max_concession_pct: "5" }) as unknown,
    });
    expect(mocks.PUT).not.toHaveBeenCalled();
  });

  it("the autonomy level is a change saved with Save, through settings", async () => {
    mocks.PUT.mockResolvedValue({ data: { autonomy_level: 2 } });
    renderPage();

    fireEvent.click(await screen.findByRole("button", { name: "Level 2: Bounded execution" }));
    expect(screen.getByText("1 change not saved")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() => {
      expect(screen.queryByText(/not saved/u)).toBeNull();
    });
    expect(mocks.PUT).toHaveBeenCalledTimes(1);
    expect(mocks.PUT).toHaveBeenCalledWith("/settings", { body: { autonomy_level: 2 } });
    expect(screen.getByRole("button", { name: "Level 2: Bounded execution" })).toHaveAttribute("aria-pressed", "true");
  });

  it("a saved limit sends the whole policy and clears the change", async () => {
    mocks.PUT.mockResolvedValue({ data: { ...policy, max_concession_pct: "5.00" } });
    renderPage();
    await lowerConcessionTo5();

    fireEvent.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() => {
      expect(screen.queryByText(/not saved/u)).toBeNull();
    });
    expect(mocks.PUT).toHaveBeenCalledWith("/policy", { body: expect.objectContaining({ max_concession_pct: "5" }) as unknown });
    expect(screen.getByLabelText(/max price concession ask/iu)).toHaveValue("5");
  });

  it("a failed save says so next to Save and keeps the change", async () => {
    mocks.PUT.mockRejectedValue(new TypeError("Failed to fetch"));
    renderPage();
    await lowerConcessionTo5();

    fireEvent.click(screen.getByRole("button", { name: "Save" }));

    expect(await screen.findByText("The policy could not be saved: the change was not applied.")).toBeInTheDocument();
    expect(screen.getByText("1 change not saved")).toBeInTheDocument();
  });

  it("a failed refresh keeps the limits and says when they loaded", async () => {
    const queryClient = renderPage();
    expect(await screen.findByLabelText(/max price concession ask/iu)).toHaveValue("12");

    mocks.GET.mockImplementation(() => Promise.reject(new TypeError("Failed to fetch")));
    await act(async () => {
      await queryClient.refetchQueries({ queryKey: ["policy"] });
    });

    expect(
      await screen.findByText(/Couldn't refresh the policy: no answer from the server\. Showing what loaded at \d\d:\d\d\./u),
    ).toBeInTheDocument();
    expect(screen.getByLabelText(/max price concession ask/iu)).toHaveValue("12");
  });

  it("a buyer sees every limit and cannot change one", async () => {
    mocks.role = "buyer";
    renderPage();

    expect(await screen.findByText("Only an admin can change policy. You can see every limit.")).toBeInTheDocument();
    expect(screen.getByLabelText(/max price concession ask/iu)).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Save" })).toBeNull();
  });

  it("a first day has no open drafts to check", async () => {
    mocks.POST.mockResolvedValue({ data: [] });
    renderPage();

    expect(
      await screen.findByText(
        "No open drafts yet. Once APRON drafts an ask, changing a limit here shows whether it would still pass.",
      ),
    ).toBeInTheDocument();
  });

  it("loading holds both panels in their final shape", () => {
    mocks.GET.mockImplementation(() => new Promise(() => undefined));
    renderPage();

    expect(screen.getByRole("status", { name: "Loading policy" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Negotiation policy" })).toBeInTheDocument();
  });
});
