import { useQuery } from "@tanstack/react-query";
import type { ReactElement } from "react";

import type { components } from "@/api/types";
import { apiClient } from "@/lib/apiClient";
import { formatTenantDateTime, useTenantTimezone } from "@/lib/tenantTime";

type AuditRow = components["schemas"]["AuditOut"];

function stateName(value: unknown): string {
  return typeof value === "string" ? value.replaceAll("_", " ") : "unknown";
}

function label(row: AuditRow): string {
  if (row.action === "negotiation.create") return "Negotiation created";
  if (row.action === "negotiation.transition") {
    return `State ${stateName(row.before?.["state"])} to ${stateName(row.after?.["state"])}`;
  }
  return row.action.replaceAll(".", " ").replaceAll("_", " ");
}

/** The negotiation's own audit trail from `GET /activity/audit`, oldest first. */
export function AuditList({ negotiationId }: { negotiationId: string }): ReactElement {
  const timezone = useTenantTimezone();
  const query = useQuery({
    queryKey: ["activity-audit", "negotiation", negotiationId],
    queryFn: async () => {
      const { data } = await apiClient.GET("/activity/audit", {
        params: { query: { entity_type: "negotiation", entity_id: negotiationId } },
      });
      if (data === undefined) throw new Error("The API returned no audit rows");
      return data;
    },
  });

  if (query.isError) {
    return (
      <p role="alert" className="text-xs text-bad">
        The audit log could not be loaded.
      </p>
    );
  }
  if (query.isPending) {
    return <p className="text-xs text-mut">Loading audit rows</p>;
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
