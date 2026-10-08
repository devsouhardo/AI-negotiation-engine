import type { components } from "@/api/types";

export type ReviewKind = components["schemas"]["ReviewKind"];

export const REVIEW_KIND_LABELS: Record<ReviewKind, string> = {
  low_confidence_extraction: "Low confidence extraction",
  item_match: "Item match",
  pack_unresolved: "Pack unresolved",
  tax_unresolved: "Tax unresolved",
  sender_mismatch: "Sender mismatch",
  firewall_blocked: "Firewall blocked",
  fabricated_number: "Fabricated number",
  retention_blocked: "Retention blocked",
  contract_renewal: "Contract renewal",
  contract_expiry: "Contract expiry",
  assumption: "Assumption",
  baseline_changed: "Baseline changed",
  other: "Other",
};

export const REVIEW_KINDS = Object.keys(REVIEW_KIND_LABELS) as ReviewKind[];

export function reviewKindLabel(kind: ReviewKind): string {
  return REVIEW_KIND_LABELS[kind];
}
