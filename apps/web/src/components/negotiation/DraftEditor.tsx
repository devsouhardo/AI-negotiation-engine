import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { useState } from "react";
import type { ReactElement } from "react";

import { buttonClass } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/states";

import { ClaimMarks, type FirewallClaim } from "./ClaimMarks";
import { supplierQuery } from "./queries";

export type DraftEditorProps = {
  body: string;
  claims: ReadonlyArray<FirewallClaim>;
  editable: boolean;
  /** The supplier the email goes to; its first contact is the mailto address (app/tools/send.py). */
  supplierId?: string;
  /** The subject line the mailto draft opens with, as the API built it (#785). */
  subject?: string;
  busy?: boolean;
  onSave?: (body: string) => void;
};

/** The "To" line: the supplier's first contact, the address the mailto draft opens with. */
function Recipient({ supplierId }: { supplierId: string }): ReactElement {
  const query = useQuery(supplierQuery(supplierId));
  const email = query.data?.contacts[0]?.email;
  if (email) return <b className="font-medium text-fg">{email}</b>;
  if (query.isPending) return <Skeleton className="mt-1 h-2.5 w-40" />;
  if (query.isError) return <span>The address could not be loaded</span>;
  return (
    <span>
      No email on file.{" "}
      <Link
        className="text-fg underline decoration-dim underline-offset-2"
        to="/suppliers/$id"
        params={{ id: supplierId }}
      >
        Add a contact
      </Link>
    </span>
  );
}

/**
 * The draft as the email it becomes: the recipient and subject, then the body with every number
 * marked by its firewall status. Editing is a plain `<textarea>` (no rich-text editor,
 * per issue #261's Don't clause) and never rewrites the buyer's own words: saving
 * posts the buyer's literal text to `PUT /negotiations/{id}/draft`, the only thing
 * that can change `body` server-side.
 */
export function DraftEditor({
  body,
  claims,
  editable,
  supplierId,
  subject,
  busy = false,
  onSave,
}: DraftEditorProps): ReactElement {
  const [editingDraft, setEditingDraft] = useState<string | null>(null);

  return (
    <div className="overflow-hidden rounded-[10px] border border-line">
      {supplierId === undefined ? null : (
        <div className="grid grid-cols-[52px_1fr] gap-x-2 border-b border-line px-3 py-2 text-[11.5px] text-mut">
          <span>To</span>
          <Recipient supplierId={supplierId} />
          {subject === undefined ? null : (
            <>
              <span>Subject</span>
              <b data-testid="draft-subject" className="font-medium text-fg">
                {subject}
              </b>
            </>
          )}
        </div>
      )}
      {editingDraft === null ? (
        <>
          <div data-testid="draft-body" className="whitespace-pre-wrap p-3 text-xs leading-relaxed">
            <ClaimMarks body={body} claims={claims} />
          </div>
          {editable && onSave ? (
            <div className="border-t border-line px-3 py-2">
              <button
                type="button"
                className={buttonClass("ghost", "sm")}
                onClick={() => {
                  setEditingDraft(body);
                }}
              >
                Edit draft
              </button>
            </div>
          ) : null}
        </>
      ) : (
        <div className="p-3">
          <label className="grid gap-1 text-[11px] text-mut">
            Draft body
            <textarea
              aria-label="Draft body"
              className="h-48 w-full rounded-md border border-line bg-bg p-2 text-xs leading-relaxed text-fg"
              value={editingDraft}
              onChange={(event) => {
                setEditingDraft(event.target.value);
              }}
              disabled={busy}
            />
          </label>
          <div className="mt-2 flex gap-2">
            <button
              type="button"
              className={buttonClass("primary", "sm")}
              disabled={busy}
              onClick={() => {
                onSave?.(editingDraft);
                setEditingDraft(null);
              }}
            >
              Save edit
            </button>
            <button
              type="button"
              className={buttonClass("ghost", "sm")}
              disabled={busy}
              onClick={() => {
                setEditingDraft(null);
              }}
            >
              Cancel
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
