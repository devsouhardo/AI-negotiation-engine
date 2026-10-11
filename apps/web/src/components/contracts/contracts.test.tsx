import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import type { components } from "@/api/types";

import { ConstraintList } from "./ConstraintList";
import { ContractsTable } from "./ContractsTable";

type Contract = components["schemas"]["ContractOut"];
type Constraint = components["schemas"]["ContractConstraintOut"];

const TENANT_ID = "11111111-1111-7111-8111-111111111111";
const CONTRACT_ID = "22222222-2222-7222-8222-222222222222";
const SUPPLIER_ID = "33333333-3333-7333-8333-333333333333";
const CONSTRAINT_ID = "44444444-4444-7444-8444-444444444444";
const REVIEW_ID = "55555555-5555-7555-8555-555555555555";
const NOW = "2026-09-24T00:00:00Z";

function constraint(overrides: Partial<Constraint> = {}): Constraint {
  return {
    id: CONSTRAINT_ID,
    tenant_id: TENANT_ID,
    contract_id: CONTRACT_ID,
    kind: "price_adjustment",
    value: { cap_pct: "0.03", index: "CPI" },
    clause_text: "Annual adjustments are capped at 3% and tied to CPI.",
    clause_ref: "4.2",
    page: 3,
    extraction_confidence: "0.99",
    created_at: NOW,
    updated_at: NOW,
    needs_review: false,
    review_item_id: null,
    used_by: [],
    ...overrides,
  };
}

function contract(overrides: Partial<Contract> = {}): Contract {
  return {
    id: CONTRACT_ID,
    tenant_id: TENANT_ID,
    supplier_id: SUPPLIER_ID,
    supplier_name: "Apex Packaging Co",
    document_id: "66666666-6666-7666-8666-666666666666",
    reference: "CON-11",
    label: overrides.reference ?? "CON-11",
    effective_at: "2025-10-01",
    expires_at: "2026-09-30",
    constraints: [],
    created_at: NOW,
    updated_at: NOW,
    days_to_expiry: null,
    renewal_notice_missed: false,
    expiry_status: "active",
    renewed_until: null,
    ...overrides,
  };
}

describe("contracts", () => {
  it("names an unreferenced contract and its supplier, never an id (#621)", () => {
    const { container } = render(
      <ContractsTable
        contracts={[
          contract({
            reference: null,
            label: "Contract with Apex Packaging Co, effective 2026-10-06",
          }),
        ]}
        supplierNames={new Map()}
      />,
    );

    expect(screen.getByRole("link", { name: /Contract with Apex/ })).toBeInTheDocument();
    expect(container).toHaveTextContent("Apex Packaging Co");
    expect(container.textContent).not.toMatch(/\b[0-9a-f]{8}\b/);
  });

  it("expiry and notice badges by API flags", () => {
    render(
      <ContractsTable
        contracts={[
          contract({ days_to_expiry: 21, renewal_notice_missed: true }),
          contract({
            id: "77777777-7777-7777-8777-777777777777",
            reference: "CON-12",
            days_to_expiry: 60,
            renewal_notice_missed: true,
          }),
        ]}
        supplierNames={new Map([[SUPPLIER_ID, "Apex Packaging Co"]])}
      />,
    );

    const expiring = screen.getByRole("row", { name: /CON-11/ });
    expect(expiring).toHaveTextContent("expires in 21d");
    expect(expiring.querySelector("[data-expiry-state='soon']")).not.toBeNull();
    expect(expiring).toHaveTextContent("notice window missed");
    expect(expiring.querySelector("[data-expiry-state='missed']")).not.toBeNull();

    const missed = screen.getByRole("row", { name: /CON-12/ });
    expect(missed).toHaveTextContent("notice window missed");
    expect(missed.querySelector("[data-expiry-state='missed']")).not.toBeNull();
  });

  it("expired row renders its state", () => {
    render(
      <ContractsTable
        contracts={[
          contract({
            days_to_expiry: -6,
            renewal_notice_missed: true,
            expiry_status: "auto_renewed",
            renewed_until: "2027-09-30",
          }),
          contract({
            id: "77777777-7777-7777-8777-777777777777",
            reference: "CON-12",
            days_to_expiry: -6,
            expiry_status: "expired",
          }),
        ]}
        supplierNames={new Map([[SUPPLIER_ID, "Apex Packaging Co"]])}
      />,
    );

    const renewed = screen.getByRole("row", { name: /CON-11/ });
    expect(renewed).toHaveTextContent("auto-renewed to Sep 30, 2027");
    expect(renewed.querySelector("[data-expiry-state='renewed']")).not.toBeNull();
    expect(renewed).toHaveTextContent("notice window missed");
    expect(renewed).not.toHaveTextContent("expires in");

    const expired = screen.getByRole("row", { name: /CON-12/ });
    expect(expired).toHaveTextContent("expired 6d ago");
    expect(expired.querySelector("[data-expiry-state='expired']")).not.toBeNull();
    expect(expired).not.toHaveTextContent("notice window missed");
  });

  it("confidentiality shows do-not-cite note", () => {
    render(
      <ContractsTable
        contracts={[
          contract({
            constraints: [
              constraint({
                kind: "confidentiality",
                value: { pricing_confidential: true },
                clause_ref: "11",
                clause_text: "Pricing must not be disclosed to third parties.",
              }),
            ],
          }),
        ]}
        supplierNames={new Map([[SUPPLIER_ID, "Apex Packaging Co"]])}
      />,
    );

    const row = screen.getByRole("row", { name: /CON-11/ });
    expect(row).toHaveTextContent("Pricing confidential");
    expect(row).toHaveTextContent("sets do-not-cite on supplier");
  });

  it("needs_review constraint badge and link", () => {
    render(
      <ConstraintList
        contract={contract({
          constraints: [
            constraint({ needs_review: true, review_item_id: REVIEW_ID }),
          ],
        })}
      />,
    );

    expect(screen.getByText("Needs review")).toBeVisible();
    expect(screen.getByRole("link", { name: /review this term/i })).toHaveAttribute(
      "href",
      `/review?item_id=${REVIEW_ID}`,
    );
  });
});
