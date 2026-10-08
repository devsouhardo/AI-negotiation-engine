import type { ReactElement } from "react";

import { formatTenantValue } from "@/lib/tenantTime";

import type { FirewallClaim, FirewallClaimStatus } from "./ClaimMarks";

const STATUS_LABEL: Record<FirewallClaimStatus, string> = {
  ok: "verified",
  excluded: "excluded",
  blocked: "blocked",
};

const STATUS_CLASS: Record<FirewallClaimStatus, string> = {
  ok: "border-ok text-ok",
  excluded: "border-line text-mut",
  blocked: "border-bad text-bad",
};

function sourceLabel(
  summary: Record<string, unknown> | null | undefined,
  timezone: string | undefined,
): string {
  if (summary === null || summary === undefined) return "not available";
  const entries = Object.entries(summary).filter(([, value]) => value !== null);
  if (entries.length === 0) return "not available";
  return entries
    .map(([key, value]) => `${key}: ${formatTenantValue(value, timezone)}`)
    .join(", ");
}

/**
 * The buyer's own target: the firewall checks it against the stored
 * negotiation target, so it passes with no evidence row and no source.
 */
function isOwnTarget(claim: FirewallClaim): boolean {
  return (
    claim.status === "ok" &&
    (claim.evidence_id ?? null) === null &&
    (claim.source_summary ?? null) === null &&
    !claim.recalculated
  );
}

/** The evidence firewall table: claim, source and recalculation, status (issue #261 mock). */
export function FirewallTable({
  claims,
  timezone,
}: {
  claims: ReadonlyArray<FirewallClaim>;
  timezone?: string | undefined;
}): ReactElement {
  return (
    <div
      className="overflow-x-auto"
      tabIndex={0}
      aria-label="Firewall claims"
    >
      {/* Focusable so a keyboard can scroll the table sideways (axe scrollable-region-focusable). */}
      <table data-testid="firewall-table" className="w-full text-xs">
        <thead>
          <tr className="border-b border-line text-left text-mut">
            <th className="py-2 pr-4 font-normal">Claim</th>
            <th className="py-2 pr-4 font-normal">Source and recalculation</th>
            <th className="py-2 font-normal">Status</th>
          </tr>
        </thead>
        <tbody>
          {claims.map((claim, index) => (
            <tr key={index} className="border-b border-line/60 align-top">
              <td className="max-w-xs py-2 pr-4">{claim.text}</td>
              <td className="max-w-xs py-2 pr-4 text-mut">
                <div>
                  {isOwnTarget(claim)
                    ? "your target"
                    : sourceLabel(claim.source_summary, timezone)}
                </div>
                {claim.recalculated ? <div>{claim.recalculated}</div> : null}
              </td>
              <td className="whitespace-nowrap py-2">
                <span
                  className={`inline-block border px-1.5 py-0.5 text-[11px] uppercase ${isOwnTarget(claim) ? "border-line text-fg" : STATUS_CLASS[claim.status]}`}
                >
                  {isOwnTarget(claim) ? "your target" : STATUS_LABEL[claim.status]}
                </span>
                {claim.reason ? (
                  <div className="mt-1 text-dim">{claim.reason}</div>
                ) : null}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
