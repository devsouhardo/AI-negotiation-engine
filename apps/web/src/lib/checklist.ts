import type { Settings } from "./settings";

export type ChecklistStatus = "done" | "pending";

// The ten items the API stores (app/schemas/settings.py ChecklistItem), in its order.
export const CHECKLIST_ROWS = [
  { key: "nda_dpa_signed", label: "NDA / DPA signed" },
  { key: "sample_received", label: "100-line PO sample received" },
  { key: "region_retention_decided", label: "Region + retention decided" },
  { key: "mailbox_connected", label: "Mailbox connected" },
  { key: "netsuite_sandbox", label: "NetSuite sandbox" },
  { key: "item_master_imported", label: "Item master imported (CSV)" },
  { key: "contracts_uploaded", label: "Contracts uploaded" },
  { key: "do_not_cite_reviewed", label: "Do-not-cite reviewed per supplier" },
  { key: "policy_limits_set", label: "Policy limits set" },
  { key: "subprocessor_list_sent", label: "Subprocessor list sent" },
] as const;

export type ChecklistKey = (typeof CHECKLIST_ROWS)[number]["key"];

/** Render the checklist from the API's stored items; anything not stored as done is pending. */
export function checklistStatus(
  checklist: Settings["checklist"],
): { key: ChecklistKey; label: string; status: ChecklistStatus }[] {
  const stored = checklist as Partial<Record<string, string>>;
  return CHECKLIST_ROWS.map((row) => ({
    key: row.key,
    label: row.label,
    status: stored[row.key] === "done" ? "done" : "pending",
  }));
}
