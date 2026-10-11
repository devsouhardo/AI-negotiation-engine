import type { ReactElement } from "react";

import type { components } from "@/api/types";
import { buttonClass } from "@/components/ui/button";
import { StatusDot } from "@/components/ui/status";
import { describeReview } from "@/lib/reviewKinds";
import type { ReviewKind } from "@/lib/reviewKinds";
import { subjectHref } from "@/lib/subjectLink";

type Approval = components["schemas"]["ApprovalOut"];
type ReviewItem = components["schemas"]["ReviewItemOut"];

export const ALSO_NEEDS_YOU_LIMIT = 6;

// A held document is red with its reason; everything else here waits on a person, so amber.
const HELD: ReadonlySet<ReviewKind> = new Set([
  "sender_mismatch",
  "firewall_blocked",
  "fabricated_number",
  "retention_blocked",
]);

function tag(kind: ReviewKind): { label: string; tone: "bad" | "need" } {
  if (HELD.has(kind)) return { label: "Held", tone: "bad" };
  if (kind === "contract_renewal" || kind === "contract_expiry") return { label: "Contract", tone: "need" };
  return { label: "Check", tone: "need" };
}

type Row = {
  id: string;
  testId: string;
  tag: { label: string; tone: "bad" | "need" };
  kind: string;
  text: string;
  href: string;
  action: string;
};

/**
 * What needs a person but is not a deal: held documents, contract dates, other review
 * questions and approvals that are not an ask. Deals already listed are left out by the caller.
 */
export function AlsoNeedsYou({
  reviews,
  approvals,
}: {
  reviews: readonly ReviewItem[];
  approvals: readonly Approval[];
}): ReactElement {
  const rows: Row[] = [
    ...approvals.map((approval) => ({
      id: approval.id,
      testId: `needs-you-approval-${approval.id}`,
      tag: { label: "Decide", tone: "need" as const },
      kind: "Approve",
      text: approval.subject_summary ?? "a purchase order",
      href: subjectHref(approval, "/approvals"),
      action: "Decide",
    })),
    ...reviews.map((review) => ({
      id: review.id,
      testId: `needs-you-review-${review.id}`,
      tag: tag(review.kind),
      // The same plain question Check asks, so Home and Check read alike.
      kind: "",
      text: describeReview(review).question,
      href: `/review?id=${encodeURIComponent(review.id)}`,
      action: "Review",
    })),
  ];
  const shown = rows.slice(0, ALSO_NEEDS_YOU_LIMIT);

  return (
    <section aria-labelledby="also-needs-you-heading">
      <h2 id="also-needs-you-heading" className="text-sm font-semibold">
        Also needs you <span className="font-normal text-dim">{rows.length}</span>
      </h2>
      {rows.length === 0 ? (
        <p className="mt-2 text-xs text-mut">Nothing else waits on you.</p>
      ) : (
        <ul className="mt-1">
          {shown.map((row) => (
            <li
              key={row.id}
              className="grid grid-cols-[5.5rem_minmax(0,1fr)_auto] items-center gap-3 border-b border-line py-2.5 text-xs"
            >
              <StatusDot tone={row.tag.tone}>{row.tag.label}</StatusDot>
              <span className="min-w-0 break-words">
                {row.kind === "" ? null : <span className="text-mut">{`${row.kind}: `}</span>}
                {row.text}
              </span>
              <a href={row.href} data-testid={row.testId} className={buttonClass("secondary", "sm")}>
                {row.action}
              </a>
            </li>
          ))}
        </ul>
      )}
      {rows.length > shown.length ? (
        <a href="/review" className="mt-2 inline-block text-xs text-mut underline hover:text-fg">
          {`All ${rows.length.toString()} in Check`}
        </a>
      ) : null}
    </section>
  );
}
