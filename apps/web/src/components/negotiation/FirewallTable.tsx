import type { ReactElement } from "react";

import { StatusDot, type Tone } from "@/components/ui/status";
import { formatPrice } from "@/lib/format";
import { formatTenantValue } from "@/lib/tenantTime";

import { claimReasonText, type FirewallClaim, type FirewallClaimStatus } from "./ClaimMarks";

const STATUS: Record<FirewallClaimStatus, { label: string; tone: Tone }> = {
  ok: { label: "verified", tone: "ok" },
  excluded: { label: "excluded", tone: "bad" },
  blocked: { label: "blocked", tone: "bad" },
};

const UNDERLINE: Record<FirewallClaimStatus, string> = {
  ok: "border-ok",
  excluded: "border-bad line-through text-mut",
  blocked: "border-bad text-bad",
};

/** Words for the evidence fields of app/services/evidence.py `_source_summary`. */
const FIELD: Record<string, string> = {
  quoted_price: "quoted",
  normalized_unit_price: "per unit",
  unit_price: "unit price",
  clause_text: "clause",
  tax_included: "tax included",
};

/** Ids and offsets mean nothing to a buyer. */
const HIDDEN = /(_id|^char_start|^char_end|^ordinal)$/u;

function sourceLabel(
  summary: Record<string, unknown> | null | undefined,
  timezone: string | undefined,
): string {
  const entries = Object.entries(summary ?? {}).filter(
    ([key, value]) => value !== null && !HIDDEN.test(key),
  );
  if (entries.length === 0) return "no source on file";
  return entries
    .map(([key, value]) => {
      const name = FIELD[key] ?? key.replace(/_at$/u, "").replaceAll("_", " ");
      const shown =
        key.endsWith("price") && typeof value === "string"
          ? formatPrice(value)
          : typeof value === "boolean"
            ? value
              ? "yes"
              : "no"
            : formatTenantValue(value, timezone);
      return `${name} ${shown}`;
    })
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

/**
 * "Every number in this email": each claim the firewall checked, its source and
 * status (issue #261 firewall, redesigned in #777). The counts and words come from
 * the stored `firewall_result`; nothing is recalculated here.
 */
export function FirewallTable({
  claims,
  timezone,
  targetSource = "the target price you set",
}: {
  claims: ReadonlyArray<FirewallClaim>;
  timezone?: string | undefined;
  /** Where the buyer's own target came from, e.g. "set by Lena Fischer, Oct 11, 2026". */
  targetSource?: string;
}): ReactElement {
  const sourced = claims.filter((claim) => claim.status === "ok").length;
  return (
    <section aria-label="Every number in this email" className="rounded-[9px] border border-line px-3 py-2.5">
      <div className="mb-1.5 flex justify-between gap-3 text-[10.5px] text-dim">
        <h3 className="font-normal">Every number in this email</h3>
        <span>
          {sourced} of {claims.length} sourced
        </span>
      </div>
      {claims.length === 0 ? (
        <p className="text-xs text-mut">This email has no numbers in it.</p>
      ) : (
        // Focusable so a keyboard can scroll the table sideways (axe scrollable-region-focusable).
        <div className="overflow-x-auto" tabIndex={0} aria-label="Firewall claims">
          <table data-testid="firewall-table" className="w-full text-xs">
            <thead className="sr-only">
              <tr>
                <th>Number and source</th>
                <th>Status</th>
              </tr>
            </thead>
            <tbody>
              {claims.map((claim, index) => {
                const own = isOwnTarget(claim);
                const status = STATUS[claim.status];
                const reason = claimReasonText(claim.reason);
                return (
                  <tr key={index} className="align-top">
                    <td className="py-1 pr-3">
                      <span className={`border-b-[1.5px] ${UNDERLINE[claim.status]}`}>{claim.text}</span>
                      <p className="mt-0.5 text-[11px] text-dim">
                        {own ? targetSource : sourceLabel(claim.source_summary, timezone)}
                        {claim.recalculated ? `, recalculated ${claim.recalculated}` : ""}
                      </p>
                      {reason ? <p className="text-[11px] text-bad">{reason}</p> : null}
                    </td>
                    <td className="whitespace-nowrap py-1 text-right text-[11px]">
                      <StatusDot tone={status.tone}>{own ? "your target" : status.label}</StatusDot>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
