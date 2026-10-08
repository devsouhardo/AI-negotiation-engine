import { useState } from "react";
import type { ReactElement } from "react";

import { checklistStatus } from "@/lib/checklist";
import type { ChecklistKey, ChecklistStatus } from "@/lib/checklist";
import type { Settings } from "@/lib/settings";

export type OnboardingChecklistProps = {
  checklist: Settings["checklist"];
  canEdit: boolean;
  onMark: (key: ChecklistKey, status: ChecklistStatus) => Promise<void>;
};

/** The stored onboarding checklist; an admin marks each manual item done or back to pending. */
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

  return (
    <div>
      <ul className="space-y-1 text-xs">
        {checklistStatus(checklist).map((row) => {
          const done = row.status === "done";
          return (
            <li key={row.key} className="flex items-center gap-2">
              <span>
                {row.label}: <span className="text-mut">{done ? "done" : "pending, not blocking"}</span>
              </span>
              {canEdit && (
                <button
                  type="button"
                  disabled={busy !== null}
                  aria-label={done ? `Mark ${row.label} pending` : `Mark ${row.label} done`}
                  onClick={() => {
                    void mark(row.key, done ? "pending" : "done");
                  }}
                  className="px-2 py-0.5 border border-line text-xs disabled:opacity-50"
                >
                  {done ? "Mark pending" : "Mark done"}
                </button>
              )}
            </li>
          );
        })}
      </ul>
      {error && <p className="mt-2 text-xs text-bad">{error}</p>}
    </div>
  );
}
