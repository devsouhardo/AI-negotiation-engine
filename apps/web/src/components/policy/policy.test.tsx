import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { components } from "@/api/types";

import { reasonText } from "@/lib/reasonCodes";

import { AutonomySelector } from "./AutonomySelector";
import { LimitsForm } from "./LimitsForm";
import { PolicyScreen } from "./PolicyScreen";
import { policyBody, toDraft } from "./policyDraft";
import { RoutingForm } from "./RoutingForm";

type Policy = components["schemas"]["NegotiationPolicyRead"];

const policy: Policy = {
  allow_contract_changes: false,
  allow_volume_commitments: false,
  auto_send_low_risk: false,
  autonomy_level: 1,
  base_currency: "USD",
  autonomy_options: [
    { level: 0, label: "Copilot", enabled: true, reason: null },
    { level: 1, label: "Draft", enabled: true, reason: null },
    { level: 2, label: "Bounded execution", enabled: true, reason: null },
    { level: 3, label: "Bounded negotiation", enabled: false, reason: "gates_not_passed" },
    { level: 4, label: "Autonomous", enabled: false, reason: "level_4_not_in_release" },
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

describe("policy screen", () => {
  it("range values render and post as integers", () => {
    const onChange = vi.fn();
    render(<LimitsForm draft={toDraft(policy)} currency="USD" readOnly={false} onChange={onChange} />);

    const concession = screen.getByLabelText(/max price concession ask/i);
    expect(concession).toHaveValue("12");
    expect(screen.getByText("12% of quoted price")).toBeInTheDocument();
    expect(screen.getByText("25,000 USD")).toBeInTheDocument();
    expect(screen.getByText("Net 60")).toBeInTheDocument();

    fireEvent.change(concession, { target: { value: "5" } });
    expect(onChange).toHaveBeenCalledWith("max_concession_pct", 5);

    const body = policyBody({ ...toDraft(policy), max_concession_pct: 5 });
    expect(body.max_concession_pct).toBe("5");
    expect(body.spend_high_threshold).toBe("25000");
    expect(body.min_supplier_score).toBe(60);
    expect(body.payment_terms_max_days).toBe(60);
  });

  it("spend threshold label shows the tenant's base currency", () => {
    render(
      <PolicyScreen
        policy={{ ...policy, base_currency: "EUR" }}
        readOnly={false}
        impact={[]}
        saveError={null}
        onDraftChange={vi.fn()}
        onSave={vi.fn()}
        onSelectLevel={vi.fn()}
      />,
    );
    expect(screen.getByText("25,000 EUR")).toBeInTheDocument();
    expect(screen.queryByText(/USD/)).not.toBeInTheDocument();
  });

  it("contract changes always disabled", () => {
    render(<LimitsForm draft={toDraft(policy)} currency="USD" readOnly={false} onChange={vi.fn()} />);

    const contract = screen.getByLabelText(/ai may propose contract changes/i);
    expect(contract).toBeDisabled();
    expect(contract).not.toBeChecked();
    expect(screen.getByText("never (Critical, admin only)")).toBeInTheDocument();
    expect(screen.getByLabelText(/ai may propose volume commitments/i)).toBeEnabled();
  });

  it("autonomy buttons disabled by API reason", () => {
    const onSelect = vi.fn();
    render(
      <AutonomySelector
        level={policy.autonomy_level}
        options={policy.autonomy_options}
        readOnly={false}
        onSelect={onSelect}
      />,
    );

    const three = screen.getByRole("button", { name: /^Level 3/ });
    expect(three).toBeDisabled();
    expect(three).toHaveAttribute("title", reasonText("gates_not_passed"));
    expect(screen.getByRole("button", { name: /^Level 4/ })).toBeDisabled();
    expect(screen.getByRole("button", { name: /^Level 1/ })).toHaveAttribute("aria-pressed", "true");

    fireEvent.click(screen.getByRole("button", { name: /^Level 0/ }));
    expect(onSelect).toHaveBeenCalledWith(0);
  });

  it("read-only for buyer", () => {
    render(
      <PolicyScreen
        policy={policy}
        readOnly={true}
        impact={[]}
        onSave={vi.fn()}
        onSelectLevel={vi.fn()}
        onDraftChange={vi.fn()}
        saveError={null}
      />,
    );

    expect(screen.queryByRole("button", { name: /save/i })).toBeNull();
    expect(screen.getByText(/only an admin can change policy/i)).toBeInTheDocument();
    for (const control of screen.getAllByRole("slider")) expect(control).toBeDisabled();
    for (const control of screen.getAllByRole("checkbox")) expect(control).toBeDisabled();
    expect(screen.getByRole("button", { name: /^Level 0/ })).toBeDisabled();
    expect(screen.queryByText(/try:/i)).toBeNull();
  });

  it("no snake_case code appears in the rendered policy screen", () => {
    const impact: components["schemas"]["DraftImpactOut"][] = [
      {
        concession_pct: null,
        item_name: "Olive oil 5L",
        negotiation_id: "neg-1",
        ok: false,
        reference_price: null,
        state: "drafting",
        supplier_name: "Meridian",
        target_price: "10.00",
        violations: [{ code: "reference_price_missing", detail: "x", actual: null, limit: null }],
      },
    ];
    const { container } = render(
      <PolicyScreen
        policy={policy}
        readOnly={false}
        impact={impact}
        onSave={vi.fn()}
        onSelectLevel={vi.fn()}
        onDraftChange={vi.fn()}
        saveError={null}
      />,
    );

    const text = container.textContent;
    expect(text).not.toMatch(/\b[a-z0-9]+_[a-z0-9_]+\b/);
    for (const el of container.querySelectorAll("[title]")) {
      expect(el.getAttribute("title")).not.toMatch(/\b[a-z0-9]+_[a-z0-9_]+\b/);
    }
    expect(screen.getByText(/would fail/i)).toHaveTextContent(reasonText("reference_price_missing"));
  });

  it("each autonomy option has an accessible name", () => {
    render(
      <AutonomySelector
        level={policy.autonomy_level}
        options={policy.autonomy_options}
        readOnly={false}
        onSelect={vi.fn()}
      />,
    );

    for (const option of policy.autonomy_options) {
      const button = screen.getByRole("button", { name: `Level ${String(option.level)}: ${option.label}` });
      expect(button).toHaveAccessibleDescription();
    }
  });

  it("routing form fixes high and critical rows", () => {
    render(<RoutingForm draft={toDraft(policy)} readOnly={false} onChange={vi.fn()} />);
    expect(screen.getByText("Admin approval, always")).toBeInTheDocument();
    expect(screen.getByText("Admin approval, mandatory, not configurable")).toBeInTheDocument();
    expect(screen.getByLabelText(/medium risk requires approval/i)).toBeChecked();
  });
});
