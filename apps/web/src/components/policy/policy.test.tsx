import { fireEvent, render, screen, within } from "@testing-library/react";
import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";

import type { components } from "@/api/types";
import { reasonText } from "@/lib/reasonCodes";

vi.mock("@tanstack/react-router", () => ({
  Link: ({ to, params, children }: { to: string; params?: { id: string }; children: ReactNode }) => (
    <a href={to.replace("$id", params?.id ?? "")}>{children}</a>
  ),
}));

import { AutonomySelector } from "./AutonomySelector";
import { DraftImpact } from "./DraftImpact";
import { LimitsForm } from "./LimitsForm";
import { PolicyScreen, type PolicyScreenProps } from "./PolicyScreen";
import { changedFields, policyBody, toDraft } from "./policyDraft";
import { RoutingForm } from "./RoutingForm";

type Policy = components["schemas"]["NegotiationPolicyRead"];
type Impact = components["schemas"]["DraftImpactOut"];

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

const saved = toDraft(policy);

function screenProps(overrides: Partial<PolicyScreenProps> = {}): PolicyScreenProps {
  return {
    policy,
    draft: saved,
    saved,
    readOnly: false,
    impact: [],
    impactError: null,
    saving: false,
    saveError: null,
    onDraftChange: vi.fn(),
    onDiscard: vi.fn(),
    onSave: vi.fn(),
    ...overrides,
  };
}

const failing: Impact = {
  concession_pct: "6.19",
  item_name: "Stretch film 500mm x 300m 17mu",
  negotiation_id: "neg-1",
  ok: false,
  reference_price: "4.85",
  state: "ASK_DRAFTED",
  supplier_name: "Bluepeak Logistics",
  target_price: "4.55",
  violations: [{ code: "concession_exceeds_limit", detail: "x", actual: "6.19", limit: "5.00" }],
};

describe("policy limits", () => {
  it("range values render with plain words and post as integers", () => {
    const onChange = vi.fn();
    render(<LimitsForm draft={saved} saved={saved} currency="USD" readOnly={false} onChange={onChange} />);

    const concession = screen.getByLabelText(/max price concession ask/i);
    expect(concession).toHaveValue("12");
    expect(concession).toHaveAccessibleDescription("how far below the quoted price an ask may go");
    expect(screen.getByTestId("policy-limit-max_concession_pct")).toHaveTextContent("12%");
    expect(screen.getByTestId("policy-limit-spend_high_threshold")).toHaveTextContent("25,000 USD");
    expect(screen.getByTestId("policy-limit-payment_terms_max_days")).toHaveTextContent("Net 60");
    expect(screen.queryByText(/^was /u)).toBeNull();

    fireEvent.change(concession, { target: { value: "5" } });
    expect(onChange).toHaveBeenCalledWith("max_concession_pct", 5);

    const body = policyBody({ ...saved, max_concession_pct: 5, autonomy_level: 2 });
    expect(body.max_concession_pct).toBe("5");
    expect(body.spend_high_threshold).toBe("25000");
    expect(body.min_supplier_score).toBe(60);
    expect(body.payment_terms_max_days).toBe(60);
    // The level saves through /settings; /policy forbids unknown fields.
    expect(body).not.toHaveProperty("autonomy_level");
  });

  it("an edited limit says what it was", () => {
    render(
      <LimitsForm
        draft={{ ...saved, max_concession_pct: 5 }}
        saved={saved}
        currency="USD"
        readOnly={false}
        onChange={vi.fn()}
      />,
    );

    expect(screen.getByTestId("policy-limit-max_concession_pct")).toHaveTextContent("5% was 12%");
    expect(screen.getByTestId("policy-limit-min_supplier_score")).not.toHaveTextContent("was");
  });

  it("volume commitments say what on and off do; contract changes are always off", () => {
    const onChange = vi.fn();
    render(<LimitsForm draft={saved} saved={saved} currency="USD" readOnly={false} onChange={onChange} />);

    const volume = screen.getByRole("switch", { name: /ai may propose volume commitments/i });
    expect(volume).not.toBeChecked();
    expect(volume).toHaveAccessibleDescription("off: asks never promise more volume");
    fireEvent.click(volume);
    expect(onChange).toHaveBeenCalledWith("allow_volume_commitments", true);

    expect(screen.queryByRole("switch", { name: /contract changes/i })).toBeNull();
    expect(screen.getByText("always off; a critical action, admin only")).toBeInTheDocument();
    expect(screen.getByText("Never")).toBeInTheDocument();
  });

  it("changed fields name every unsaved value", () => {
    expect(changedFields(saved, saved)).toEqual([]);
    expect(changedFields({ ...saved, max_concession_pct: 5, autonomy_level: 2 }, saved)).toEqual([
      "max_concession_pct",
      "autonomy_level",
    ]);
  });
});

describe("who approves", () => {
  it("high and critical are fixed; low and medium say who approves", () => {
    const onChange = vi.fn();
    render(<RoutingForm draft={saved} readOnly={false} onChange={onChange} />);

    expect(screen.getByText("an admin approves, always")).toBeInTheDocument();
    expect(screen.getByText("an admin approves; cannot be changed")).toBeInTheDocument();
    expect(screen.getAllByText("fixed")).toHaveLength(2);

    const low = screen.getByRole("switch", { name: /low risk approved by policy/i });
    expect(low).not.toBeChecked();
    expect(low).toHaveAccessibleDescription("a buyer or admin approves");
    const medium = screen.getByRole("switch", { name: /medium risk needs a person/i });
    expect(medium).toBeChecked();
    expect(medium).toHaveAccessibleDescription("a buyer or admin approves");

    fireEvent.click(low);
    expect(onChange).toHaveBeenCalledWith("auto_send_low_risk", true);
  });
});

describe("autonomy levels", () => {
  it("levels disabled by API reason, each with what it means", () => {
    const onSelect = vi.fn();
    render(<AutonomySelector level={1} options={policy.autonomy_options} readOnly={false} onSelect={onSelect} />);

    const three = screen.getByRole("button", { name: "Level 3: Bounded negotiation" });
    expect(three).toBeDisabled();
    expect(three).toHaveAttribute("title", reasonText("gates_not_passed"));
    expect(three).toHaveAccessibleDescription(
      "unlocks after the safety checks pass: every claim traced, no unauthorized action in attack tests",
    );
    expect(screen.getByRole("button", { name: "Level 4: Autonomous" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Level 1: Draft" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: "Level 0: Copilot" })).toHaveAccessibleDescription(
      "APRON only recommends",
    );

    fireEvent.click(screen.getByRole("button", { name: "Level 2: Bounded execution" }));
    expect(onSelect).toHaveBeenCalledWith(2);
  });
});

describe("effect on open drafts", () => {
  it("a failing ask names the limit it breaks", () => {
    render(<DraftImpact impact={[failing, { ...failing, negotiation_id: "neg-2", ok: true, violations: [] }]} error={null} unsaved />);

    const row = screen.getByTestId("draft-impact-neg-1");
    expect(row).toHaveTextContent("Bluepeak Logistics · Stretch film 500mm x 300m 17mu");
    expect(row).toHaveTextContent("6.19% ask");
    expect(row).toHaveTextContent("would fail: above the 5% limit");
    expect(within(row).getByRole("link")).toHaveAttribute("href", "/negotiations/neg-1");
    expect(screen.getByTestId("draft-impact-neg-2")).toHaveTextContent("passes");
    expect(screen.getByText("checked against your unsaved limits")).toBeInTheDocument();
  });

  it("says it is checking until the first check answers, never a blank panel", () => {
    render(<DraftImpact impact={undefined} error={null} unsaved={false} />);
    expect(screen.getByText("Checking open drafts against these limits")).toBeInTheDocument();
  });

  it("a first day has no open drafts to check", () => {
    render(<DraftImpact impact={[]} error={null} unsaved={false} />);

    expect(
      screen.getByText(
        "No open drafts yet. Once APRON drafts an ask, changing a limit here shows whether it would still pass.",
      ),
    ).toBeInTheDocument();
  });
});

describe("policy screen", () => {
  it("unsaved changes are named at the top with Discard and Save", () => {
    const onDiscard = vi.fn();
    const onSave = vi.fn();
    render(
      <PolicyScreen {...screenProps({ draft: { ...saved, max_concession_pct: 5 }, onDiscard, onSave })} />,
    );

    expect(screen.getByText("1 change not saved")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Discard" }));
    expect(onDiscard).toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(onSave).toHaveBeenCalled();
  });

  it("with nothing changed Save waits and nothing is named", () => {
    render(<PolicyScreen {...screenProps()} />);

    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Discard" })).toBeNull();
    expect(screen.queryByText(/not saved/u)).toBeNull();
  });

  it("a failed save says so next to Save", () => {
    render(
      <PolicyScreen
        {...screenProps({
          draft: { ...saved, max_concession_pct: 5 },
          saveError: "The policy could not be saved: the change was not applied.",
        })}
      />,
    );

    expect(screen.getByRole("alert")).toHaveTextContent("The policy could not be saved: the change was not applied.");
  });

  it("spend threshold shows the tenant's base currency", () => {
    render(<PolicyScreen {...screenProps({ policy: { ...policy, base_currency: "EUR" } })} />);

    expect(screen.getByText("25,000 EUR")).toBeInTheDocument();
    expect(screen.queryByText(/USD/u)).not.toBeInTheDocument();
  });

  it("read-only for a buyer", () => {
    render(<PolicyScreen {...screenProps({ readOnly: true })} />);

    expect(screen.getByText("Only an admin can change policy. You can see every limit.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /save/i })).toBeNull();
    expect(screen.queryByRole("button", { name: /discard/i })).toBeNull();
    for (const control of screen.getAllByRole("slider")) expect(control).toBeDisabled();
    for (const control of screen.getAllByRole("switch")) expect(control).toBeDisabled();
    expect(screen.getByRole("button", { name: /^Level 0/u })).toBeDisabled();
  });

  it("no snake_case code appears in the rendered policy screen", () => {
    const { container } = render(
      <PolicyScreen
        {...screenProps({
          impact: [
            {
              ...failing,
              concession_pct: null,
              violations: [{ code: "reference_price_missing", detail: "x", actual: null, limit: null }],
            },
          ],
        })}
      />,
    );

    expect(container.textContent).not.toMatch(/\b[a-z0-9]+_[a-z0-9_]+\b/u);
    for (const el of container.querySelectorAll("[title]")) {
      expect(el.getAttribute("title")).not.toMatch(/\b[a-z0-9]+_[a-z0-9_]+\b/u);
    }
    expect(screen.getByText(/would fail/iu)).toHaveTextContent(
      "would fail: there is no reference price to measure the ask against",
    );
  });
});
