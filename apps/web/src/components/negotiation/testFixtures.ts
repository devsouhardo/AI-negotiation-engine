import type { components } from "@/api/types";

type Schemas = components["schemas"];

// Test data shaped like the API's negotiation detail (Bluepeak stretch film, the mock's example).

export const OWNER = "00000000-0000-4000-8000-0000000000a1";
export const ADMIN = "00000000-0000-4000-8000-0000000000a2";

export function message(overrides: Partial<Schemas["NegotiationMessageOut"]> = {}): Schemas["NegotiationMessageOut"] {
  return {
    id: "msg-out-1",
    body: "Hello Bluepeak team,\n\nWe are requesting 4.55/unit, in line with recent renewals.",
    claims: [],
    classification: null,
    direction: "out",
    firewall_result: { ok: true, claims: [{ text: "4.55/unit", status: "ok", evidence_id: null, source_summary: null }] },
    in_reply_to: null,
    message_id: null,
    round: 1,
    sent_at: null,
    status: "drafted",
    ...overrides,
  };
}

export function approval(overrides: Partial<Schemas["ApprovalOut"]> = {}): Schemas["ApprovalOut"] {
  return {
    action: "send_ask",
    agreed_from: null,
    allowed_actions: ["approve", "reject"],
    created_at: "2026-10-11T10:06:00Z",
    decided_at: null,
    decided_by: null,
    decided_by_name: null,
    id: "apr-1",
    policy_result: { ok: true, violations: [] },
    reason: "",
    requested_by: OWNER,
    requested_by_name: "Lena Fischer",
    risk_tier: "medium",
    status: "pending",
    subject_id: "msg-out-1",
    subject_link: { href: "/negotiations/neg-1", params: { id: "neg-1" }, route: "/negotiations/$id", search: {} },
    subject_summary: "Bluepeak Logistics, Stretch film 500mm x 300m 17mu, 4.550 USD",
    subject_type: "negotiation_message",
    tenant_id: "tenant-1",
    updated_at: "2026-10-11T10:06:00Z",
    why_this_tier: ["ordinary_price_delivery_or_terms_ask"],
    ...overrides,
  };
}

export function negotiation(overrides: Partial<Schemas["NegotiationDetailOut"]> = {}): Schemas["NegotiationDetailOut"] {
  return {
    approvals: [],
    baseline_price: "4.900000",
    canonical_item_id: "item-1",
    closed_at: null,
    closed_outcome: null,
    counter: null,
    created_at: "2026-10-11T10:00:00Z",
    currency: "USD",
    draft_error: null,
    drafting: false,
    email_subject: "Negotiation ask - ref neg-1",
    evidence_exclusions_count: 0,
    id: "neg-1",
    item_name: "Stretch film 500mm x 300m 17mu",
    messages: [],
    opportunity_id: "opp-1",
    owner_name: "Lena Fischer",
    owner_user_id: OWNER,
    policy_floor: "4.312000",
    policy_summary: {
      max_concession_pct: "12.00",
      min_supplier_score: 60,
      payment_terms_max_days: 60,
      policy_floor: "4.312000",
    },
    reference_price: "4.900000",
    risk_tier: null,
    round: 1,
    state: "INITIATED",
    supplier_id: "sup-1",
    supplier_name: "Bluepeak Logistics",
    target_price: null,
    tenant_id: "tenant-1",
    updated_at: "2026-10-11T10:00:00Z",
    walk_away_price: null,
    ...overrides,
  };
}
