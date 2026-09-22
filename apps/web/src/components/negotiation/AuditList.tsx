import type { ReactElement } from "react";

import type { components } from "@/api/types";

type NegotiationMessage = components["schemas"]["NegotiationMessageOut"];
type Approval = components["schemas"]["ApprovalOut"];

type Entry = { at: string; text: string };

function messageEntries(message: NegotiationMessage): Entry[] {
  const entries: Entry[] = [];
  const createdLabel = message.direction === "out" ? "Draft" : "Reply";
  entries.push({
    at: message.sent_at ?? "",
    text: `Round ${String(message.round)}: ${createdLabel.toLowerCase()} ${message.status}`,
  });
  if (message.sent_at !== null) {
    entries.push({ at: message.sent_at, text: `Round ${String(message.round)}: sent` });
  }
  return entries;
}

function approvalEntries(approval: Approval): Entry[] {
  const entries: Entry[] = [
    {
      at: approval.created_at,
      text: `Approval requested (${approval.risk_tier} risk)`,
    },
  ];
  if (approval.decided_at !== null) {
    entries.push({
      at: approval.decided_at,
      text: `Approval ${approval.status}${approval.reason ? `: ${approval.reason}` : ""}`,
    });
  }
  return entries;
}

/**
 * A chronological feed built from the negotiation's own messages and
 * approvals -- the same rows the workspace already shows elsewhere, just
 * ordered as a log. `GET /activity/audit` (issue #272) will let this show
 * the full agent-run action trail once that endpoint ships; until then this
 * never calls a route the API does not yet serve.
 */
export function AuditList({
  messages,
  approvals,
}: {
  messages: ReadonlyArray<NegotiationMessage>;
  approvals: ReadonlyArray<Approval>;
}): ReactElement {
  const entries = [
    ...messages.flatMap(messageEntries),
    ...approvals.flatMap(approvalEntries),
  ].sort((left, right) => left.at.localeCompare(right.at));

  if (entries.length === 0) {
    return (
      <p data-testid="audit-log" className="text-xs text-dim">
        No actions yet.
      </p>
    );
  }

  return (
    <ul data-testid="audit-log" className="grid gap-1 text-xs">
      {entries.map((entry, index) => (
        <li key={index} className="border-b border-line/60 py-1 text-mut">
          {entry.at === "" ? null : (
            <span className="mr-2 text-dim">{entry.at.slice(0, 19).replace("T", " ")}</span>
          )}
          {entry.text}
        </li>
      ))}
    </ul>
  );
}
