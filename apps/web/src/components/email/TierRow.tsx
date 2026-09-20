import type { ReactElement, ReactNode } from "react";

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

const STATUS_CLASSES: Record<TierRowStatus, string> = {
  connected: "text-ok",
  not_configured: "text-mut",
  pending: "text-warn",
  error: "text-bad",
};

const STATUS_LABELS: Record<TierRowStatus, string> = {
  connected: "connected",
  not_configured: "not configured",
  pending: "pending",
  error: "error",
};

export function TierRow({
  label,
  title,
  status,
  detail,
  lastSyncedAt,
  error,
  action,
}: TierRowProps): ReactElement {
  return (
    <tr className="border-b border-mut/20">
      <td className="py-2.5 pr-4 font-mono text-xs text-mut whitespace-nowrap">
        {label}
      </td>
      <td className="py-2.5 pr-4 text-xs font-medium text-fg whitespace-nowrap">
        {title}
      </td>
      <td
        className={`py-2.5 pr-4 text-xs ${STATUS_CLASSES[status]} whitespace-nowrap`}
      >
        {STATUS_LABELS[status]}
      </td>
      <td className="py-2.5 pr-4 text-xs text-mut">
        <span>{detail}</span>
        {lastSyncedAt && (
          <span className="ml-2 text-dim text-[11px]">
            (last sync: {lastSyncedAt})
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
