import { useQuery } from "@tanstack/react-query";
import type { ReactElement } from "react";

import type { components } from "@/api/types";
import { Skeleton } from "@/components/ui/states";
import { formatTenantDateTime, useTenantTimezone } from "@/lib/tenantTime";

import { negotiationAuditQuery } from "./queries";

type AuditRow = components["schemas"]["AuditOut"];

/** What entering each stored state means to a person. */
const ENTERED: Record<string, string> = {
  INITIATED: "Started",
  TARGET_SET: "Target set",
  ASK_DRAFTED: "Draft ready",
  WAITING_APPROVAL: "Sent for approval",
  SENT: "Marked sent",
  SUPPLIER_RESPONSE: "Supplier replied",
  ACCEPT: "Agreed in writing",
  COUNTER: "Supplier countered",
  REJECT: "Supplier declined",
  CLOSED: "Closed",
};

const ACTIONS: Record<string, string> = {
  "negotiation.create": "Negotiation created",
  "negotiation.draft_requested": "Draft requested",
  "negotiation.risk_tier": "Risk scored",
  "negotiation.policy_refused": "Target refused by policy",
};

function label(row: AuditRow): string {
  if (row.action === "negotiation.transition") {
    const state = row.after?.["state"];
    return (typeof state === "string" ? ENTERED[state] : undefined) ?? "State changed";
  }
  return ACTIONS[row.action] ?? row.action.replaceAll(".", " ").replaceAll("_", " ");
}

/** The negotiation's own audit trail from `GET /activity/audit`, oldest first. */
export function AuditList({ negotiationId }: { negotiationId: string }): ReactElement {
  const timezone = useTenantTimezone();
  const query = useQuery(negotiationAuditQuery(negotiationId));

  if (query.isPending) {
    return (
      <div role="status" aria-label="Loading history" className="grid gap-2 py-1">
        <Skeleton className="h-2.5 w-2/3" />
        <Skeleton className="h-2.5 w-1/2" />
      </div>
    );
  }
  if (query.isError) {
    return <p className="text-xs text-bad">The history could not be loaded.</p>;
  }

  const rows = [...query.data.items].sort((left, right) =>
    left.created_at.localeCompare(right.created_at),
  );
  if (rows.length === 0) {
    return (
      <p data-testid="audit-log" className="text-xs text-dim">
        No actions yet.
      </p>
    );
  }

  return (
    <ul data-testid="audit-log" className="grid gap-1 text-xs">
      {rows.map((row) => (
        <li key={row.id} className="border-b border-line/60 py-1 text-mut">
          <span className="mr-2 text-dim">{formatTenantDateTime(row.created_at, timezone)}</span>
          {label(row)}
        </li>
      ))}
    </ul>
  );
}
