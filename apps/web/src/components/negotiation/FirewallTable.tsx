import type { ReactElement } from "react";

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

function sourceLabel(summary: Record<string, unknown> | null | undefined): string {
  if (summary === null || summary === undefined) return "not available";
  const entries = Object.entries(summary).filter(([, value]) => value !== null);
  if (entries.length === 0) return "not available";
  return entries.map(([key, value]) => `${key}: ${String(value)}`).join(", ");
}

/** The evidence firewall table: claim, source and recalculation, status (issue #261 mock). */
export function FirewallTable({
  claims,
}: {
  claims: ReadonlyArray<FirewallClaim>;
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
                <div>{sourceLabel(claim.source_summary)}</div>
                {claim.recalculated ? <div>{claim.recalculated}</div> : null}
              </td>
              <td className="whitespace-nowrap py-2">
                <span
                  className={`inline-block border px-1.5 py-0.5 text-[11px] uppercase ${STATUS_CLASS[claim.status]}`}
                >
                  {STATUS_LABEL[claim.status]}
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
