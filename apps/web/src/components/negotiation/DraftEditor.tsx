import { useState } from "react";
import type { ReactElement } from "react";

import { ClaimMarks, type FirewallClaim } from "./ClaimMarks";

export type DraftEditorProps = {
  body: string;
  claims: ReadonlyArray<FirewallClaim>;
  editable: boolean;
  busy?: boolean;
  onSave: (body: string) => void;
};

/**
 * Read view with claim marks, and an edit view that is a plain `<textarea>`
 * (no rich-text editor, per issue #261's Don't clause). Editing never
 * rewrites the buyer's own words: saving posts the buyer's literal text to
 * `PUT /negotiations/{id}/draft`, which is the only thing that can change
 * `body` server-side.
 */
export function DraftEditor({
  body,
  claims,
  editable,
  busy = false,
  onSave,
}: DraftEditorProps): ReactElement {
  const [editingDraft, setEditingDraft] = useState<string | null>(null);

  if (editingDraft === null) {
    return (
      <div>
        <div
          data-testid="draft-body"
          className="whitespace-pre-wrap border border-line p-3 text-xs"
        >
          <ClaimMarks body={body} claims={claims} />
        </div>
        {editable ? (
          <button
            type="button"
            className="mt-2 border border-line px-2 py-1 text-xs hover:border-fg"
            onClick={() => {
              setEditingDraft(body);
            }}
          >
            Edit draft
          </button>
        ) : null}
      </div>
    );
  }
  const draft = editingDraft;

  return (
    <div>
      <label className="grid gap-1 text-[11px] text-mut">
        Draft body
        <textarea
          aria-label="Draft body"
          className="h-40 w-full border border-line bg-bg p-2 text-xs text-fg"
          value={draft}
          onChange={(event) => {
            setEditingDraft(event.target.value);
          }}
          disabled={busy}
        />
      </label>
      <div className="mt-2 flex gap-2">
        <button
          type="button"
          className="border border-fg bg-fg px-2 py-1 text-xs text-bg disabled:cursor-not-allowed disabled:opacity-40"
          disabled={busy}
          onClick={() => {
            onSave(draft);
            setEditingDraft(null);
          }}
        >
          Save edit
        </button>
        <button
          type="button"
          className="border border-line px-2 py-1 text-xs hover:border-fg disabled:cursor-not-allowed disabled:opacity-40"
          disabled={busy}
          onClick={() => {
            setEditingDraft(null);
          }}
        >
          Cancel
        </button>
      </div>
    </div>
  );
}
