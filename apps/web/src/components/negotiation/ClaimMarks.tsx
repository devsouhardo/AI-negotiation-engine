import type { ReactElement } from "react";

import { reasonText } from "@/lib/reasonCodes";

export type FirewallClaimStatus = "ok" | "excluded" | "blocked";

/** One entry of `NegotiationMessageOut.firewall_result.claims` (app/services/firewall.py `CheckedClaim`). */
export type FirewallClaim = {
  text: string;
  status: FirewallClaimStatus;
  reason?: string | null;
  source_summary?: Record<string, unknown> | null;
  recalculated?: string | null;
  evidence_id?: string | null;
};

export type Firewall = { ok: boolean; claims: FirewallClaim[] };

/** A message's stored `firewall_result`, or null before the firewall has run on it. */
export function parseFirewall(
  message: { firewall_result: Record<string, unknown> | null } | null | undefined,
): Firewall | null {
  if (message?.firewall_result == null) return null;
  const raw = message.firewall_result as { ok?: unknown; claims?: unknown };
  const claims = Array.isArray(raw.claims)
    ? raw.claims.filter(
        (claim): claim is FirewallClaim =>
          typeof claim === "object" &&
          claim !== null &&
          typeof (claim as { text?: unknown }).text === "string" &&
          typeof (claim as { status?: unknown }).status === "string",
      )
    : [];
  return { ok: raw.ok === true, claims };
}

export type MarkSegment = {
  start: number;
  end: number;
  text: string;
  status: FirewallClaimStatus | "plain";
  reason?: string | null;
};

/**
 * Split `body` into non-overlapping segments per claim text span.
 *
 * The firewall stores no character offsets, only each claim's own exact
 * substring of the drafted body (`CheckedClaim.text`); a span is this
 * substring's first occurrence. When two claims' text overlaps, the earlier
 * claim in the array keeps every character it already covers and the later
 * claim keeps only what remains -- so spans never overlap in the rendered
 * output, they are split at the boundary instead. A character covered by no
 * claim (an "unclaimed" number the firewall already flagged as its own
 * `blocked` claim entry) renders as plain text only if truly no claim
 * matched it; the firewall's own orphan-number claim is what actually turns
 * it red, never a client-side number scan.
 */
export function computeMarks(
  body: string,
  claims: ReadonlyArray<FirewallClaim>,
): MarkSegment[] {
  const owner = new Array<number>(body.length).fill(-1);
  const spans: Array<{ start: number; end: number; index: number }> = [];

  claims.forEach((claim, index) => {
    if (claim.text === "") return;
    const start = body.indexOf(claim.text);
    if (start === -1) return;
    spans.push({ start, end: start + claim.text.length, index });
  });

  for (const span of spans) {
    for (let position = span.start; position < span.end; position += 1) {
      if (owner[position] === -1) owner[position] = span.index;
    }
  }

  const segments: MarkSegment[] = [];
  let i = 0;
  while (i < body.length) {
    const currentOwner = owner[i] ?? -1;
    let j = i + 1;
    while (j < body.length && (owner[j] ?? -1) === currentOwner) j += 1;
    const text = body.slice(i, j);
    const claim = currentOwner === -1 ? undefined : claims[currentOwner];
    if (claim === undefined) {
      segments.push({ start: i, end: j, text, status: "plain" });
    } else {
      segments.push({
        start: i,
        end: j,
        text,
        status: claim.status,
        reason: claim.reason ?? null,
      });
    }
    i = j;
  }
  return segments;
}

const STATUS_TITLE: Record<FirewallClaimStatus, string> = {
  ok: "verified",
  excluded: "excluded by do-not-cite",
  blocked: "blocked, no evidence",
};

/** Firewall reason codes (app/services/firewall.py) in words; free-text reasons pass through. */
const CLAIM_REASONS: Record<string, string> = {
  excluded_evidence: "comes from a do-not-cite source",
  "unclaimed number": "no source for this number",
};

export function claimReasonText(reason: string | null | undefined): string | undefined {
  if (!reason) return undefined;
  const violation = /^policy violation: (\w+)$/u.exec(reason)?.[1];
  if (violation !== undefined) return reasonText(violation).replace(/\.$/u, "");
  return CLAIM_REASONS[reason] ?? reason.replaceAll("_", " ");
}

export function ClaimMarks({
  body,
  claims,
}: {
  body: string;
  claims: ReadonlyArray<FirewallClaim>;
}): ReactElement {
  const segments = computeMarks(body, claims);
  return (
    <>
      {segments.map((segment, index) => {
        if (segment.status === "plain") {
          return <span key={index}>{segment.text}</span>;
        }
        if (segment.status === "ok") {
          return (
            <mark
              key={index}
              className="border-b-[1.5px] border-ok bg-transparent text-fg"
              title={STATUS_TITLE.ok}
            >
              {segment.text}
            </mark>
          );
        }
        if (segment.status === "excluded") {
          return (
            <s
              key={index}
              className="text-mut decoration-mut"
              title={claimReasonText(segment.reason) ?? STATUS_TITLE.excluded}
            >
              {segment.text}
            </s>
          );
        }
        return (
          <mark
            key={index}
            data-testid="claim-blocked"
            className="border-b-[1.5px] border-bad bg-transparent text-bad"
            title={claimReasonText(segment.reason) ?? STATUS_TITLE.blocked}
          >
            {segment.text}
          </mark>
        );
      })}
    </>
  );
}
