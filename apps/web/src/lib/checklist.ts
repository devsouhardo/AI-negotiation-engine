import type { Settings } from "./settings";

export type ChecklistStatus = "done" | "pending";

export const CHECKLIST_ROWS = [
  { key: "nda_dpa_signed", label: "NDA / DPA signed" },
  { key: "sample_received", label: "100-line PO sample received" },
  { key: "region_retention_decided", label: "Region + retention decided" },
  { key: "m365_admin_consent", label: "M365 admin consent" },
  { key: "ms_publisher_verified", label: "Microsoft publisher verification" },
  { key: "google_oauth_verified", label: "Google OAuth verification" },
  { key: "netsuite_sandbox", label: "NetSuite sandbox" },
  { key: "item_master_imported", label: "Item master imported (CSV)" },
  { key: "contracts_uploaded", label: "Contracts uploaded" },
  { key: "do_not_cite_reviewed", label: "Do-not-cite reviewed per supplier" },
  { key: "policy_limits_set", label: "Policy limits set" },
  { key: "subprocessor_list_sent", label: "Subprocessor list sent" },
] as const;

export type ChecklistKey = (typeof CHECKLIST_ROWS)[number]["key"];

export function checklistStatus(
  settings: Pick<Settings, "region" | "retention_days">,
  extras?: Partial<Record<ChecklistKey, ChecklistStatus>>,
): { key: ChecklistKey; label: string; status: ChecklistStatus }[] {
  return CHECKLIST_ROWS.map((row) => {
    let status: ChecklistStatus = "pending";

    if (extras && row.key in extras) {
      const extrasValue = extras[row.key];
      if (extrasValue) {
        status = extrasValue;
      }
    } else if (row.key === "region_retention_decided") {
      const hasRetention =
        Number.isInteger(settings.retention_days) &&
        settings.retention_days > 0;
      if (hasRetention) {
        status = "done";
      }
    }

    return {
      key: row.key,
      label: row.label,
      status,
    };
  });
}
