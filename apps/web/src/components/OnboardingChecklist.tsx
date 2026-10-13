import { Link } from "@tanstack/react-router";
import type { LinkProps } from "@tanstack/react-router";
import { useState } from "react";
import type { ReactElement } from "react";

import { buttonClass } from "@/components/ui/button";
import { checklistStatus } from "@/lib/checklist";
import type { ChecklistKey, ChecklistStatus } from "@/lib/checklist";
import type { Settings } from "@/lib/settings";

export type OnboardingChecklistProps = {
  checklist: Settings["checklist"];
  canEdit: boolean;
  onMark: (key: ChecklistKey, status: ChecklistStatus) => Promise<void>;
};

// The screen that does each step; steps done outside APRON (NDA, NetSuite, subprocessors) have none.
const STEP_SCREENS: Partial<Record<ChecklistKey, { label: string; to: NonNullable<LinkProps["to"]> }>> = {
  sample_received: { label: "Add documents", to: "/documents/upload" },
  mailbox_connected: { label: "Connect mailbox", to: "/setup/mailboxes" },
  item_master_imported: { label: "Import item list", to: "/documents/upload" },
  contracts_uploaded: { label: "Upload contract", to: "/contracts" },
  do_not_cite_reviewed: { label: "Open suppliers", to: "/suppliers" },
  policy_limits_set: { label: "Open Policy", to: "/policy" },
};

/**
 * The stored onboarding checklist, done steps first: one segment per step, and each pending step links to the
 * screen that does it, when APRON has one. An admin marks each step done or back to pending; none of them block work.
 */
export function OnboardingChecklist({ checklist, canEdit, onMark }: OnboardingChecklistProps): ReactElement {
  const [busy, setBusy] = useState<ChecklistKey | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function mark(key: ChecklistKey, status: ChecklistStatus): Promise<void> {
    setBusy(key);
    setError(null);
    try {
      await onMark(key, status);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "The change could not be saved.");
    } finally {
      setBusy(null);
    }
  }

  // Done first, then the steps a screen here does, then the ones done outside APRON; stable within each.
  const rank = (row: { key: ChecklistKey; status: ChecklistStatus }): number =>
    row.status === "done" ? 0 : STEP_SCREENS[row.key] ? 1 : 2;
  const ordered = checklistStatus(checklist).sort((a, b) => rank(a) - rank(b));

  return (
    <div className="text-xs">
      <div aria-hidden="true" className="mt-2 mb-1 flex gap-[3px]">
        {ordered.map((row) => (
          <span key={row.key} className={`h-1 flex-1 rounded-full ${row.status === "done" ? "bg-ok" : "bg-sur2"}`} />
        ))}
      </div>
      <ul>
        {ordered.map((row) => {
          const done = row.status === "done";
          const screenLink = done ? undefined : STEP_SCREENS[row.key];
          return (
            <li key={row.key} className="flex flex-wrap items-center gap-2 border-b border-line/50 py-1.5">
              <span
                aria-hidden="true"
                className={`grid size-4 shrink-0 place-items-center rounded border-[1.5px] text-[10px] ${done ? "border-ok text-ok" : "border-[#3a3a3a]"}`}
              >
                {done ? "✓" : ""}
              </span>
              <span className={done ? "text-mut" : ""}>
                {row.label}
                <span className="sr-only">{done ? ", done" : ", pending"}</span>
              </span>
              <span className="ml-auto flex flex-wrap items-center gap-2">
                {screenLink ? (
                  <Link to={screenLink.to} className={buttonClass("secondary", "sm")}>
                    {screenLink.label}
                  </Link>
                ) : null}
                {canEdit ? (
                  <button
                    type="button"
                    disabled={busy !== null}
                    aria-label={done ? `Mark ${row.label} pending` : `Mark ${row.label} done`}
                    onClick={() => {
                      void mark(row.key, done ? "pending" : "done");
                    }}
                    className={buttonClass("ghost", "sm")}
                  >
                    {done ? "Mark pending" : "Mark done"}
                  </button>
                ) : null}
              </span>
            </li>
          );
        })}
      </ul>
      {error === null ? null : (
        <p role="alert" className="mt-2 text-bad">
          {error}
        </p>
      )}
    </div>
  );
}
