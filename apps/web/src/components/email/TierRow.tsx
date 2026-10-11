import type { ReactElement, ReactNode } from "react";

import { StatusDot, type Tone } from "@/components/ui/status";
import { formatTenantDateTime, useTenantTimezone } from "@/lib/tenantTime";

export type TierRowStatus = "connected" | "not_configured" | "pending" | "error";

export type TierRowProps = {
  label: string;
  title: string;
  status: TierRowStatus;
  detail: string;
  lastSyncedAt?: string | null;
  error?: string | null;
  action?: ReactNode;
};

const STATUS_LABELS: Record<TierRowStatus, string> = {
  connected: "connected",
  not_configured: "not configured",
  pending: "pending",
  error: "error",
};

/** Pending is amber only when this row carries the button that resolves it. */
function tone(status: TierRowStatus, actionable: boolean): Tone {
  if (status === "connected") return "ok";
  if (status === "error") return "bad";
  return status === "pending" && actionable ? "need" : "idle";
}

export function TierRow({
  label,
  title,
  status,
  detail,
  lastSyncedAt,
  error,
  action,
}: TierRowProps): ReactElement {
  const timezone = useTenantTimezone();
  return (
    <tr className="border-b border-mut/20">
      <td className="py-2.5 pr-4 font-mono text-xs text-mut whitespace-nowrap">
        {label}
      </td>
      <td className="py-2.5 pr-4 text-xs font-medium text-fg whitespace-nowrap">
        {title}
      </td>
      <td className="py-2.5 pr-4 text-xs whitespace-nowrap">
        <StatusDot tone={tone(status, action !== undefined)}>
          {STATUS_LABELS[status]}
        </StatusDot>
      </td>
      <td className="py-2.5 pr-4 text-xs text-mut">
        <span>{detail}</span>
        {lastSyncedAt && (
          <span className="ml-2 text-dim text-[11px]">
            (last sync: {formatTenantDateTime(lastSyncedAt, timezone)})
          </span>
        )}
        {error && (
          <span className="ml-2 text-bad text-[11px]">
            ({error})
          </span>
        )}
      </td>
      <td className="py-2.5 text-right whitespace-nowrap">
        {action}
      </td>
    </tr>
  );
}
