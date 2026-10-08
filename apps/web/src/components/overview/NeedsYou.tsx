import type { ReactElement } from "react";

import type { components } from "@/api/types";
import { memberName, type MemberLike } from "@/lib/memberName";
import { REVIEW_KIND_LABELS } from "@/lib/reviewKinds";
import { subjectHref } from "@/lib/subjectLink";

type Approval = components["schemas"]["ApprovalOut"];
type Negotiation = components["schemas"]["NegotiationOut"];
type ReviewItem = components["schemas"]["ReviewItemOut"];

// Each group is capped so approvals and counters stay in view; the rest are
// one "View all" link away on their own screen.
export const NEEDS_YOU_GROUP_LIMIT = 5;

const ROW =
  "grid grid-cols-[4.8rem_minmax(0,1fr)] items-start gap-x-3 gap-y-1 py-2 text-xs hover:bg-sur sm:grid-cols-[4.8rem_minmax(0,1fr)_minmax(0,auto)]";
const SIDE =
  "col-start-2 min-w-0 break-words text-mut sm:col-start-auto sm:text-right";
const MAIN = "min-w-0 break-words";

export function NeedsYou({
  approvals,
  counters,
  reviews,
  members = [],
  loading = false,
  errors = [],
}: {
  approvals: readonly Approval[];
  counters: readonly Negotiation[];
  reviews: readonly ReviewItem[];
  members?: readonly MemberLike[];
  loading?: boolean;
  errors?: readonly string[];
}): ReactElement {
  const hasRows = approvals.length > 0 || counters.length > 0 || reviews.length > 0;

  return (
    <section aria-labelledby="needs-you-heading">
      <h2 id="needs-you-heading" className="mb-2 text-sm font-medium">
        Needs you
      </h2>
      {loading ? <p className="mb-2 text-xs text-mut">Loading items that need you</p> : null}
      {errors.map((error, index) => (
        <p
          key={`${String(index)}-${error}`}
          role="alert"
          className="mb-2 text-xs text-bad"
        >
          {error}
        </p>
      ))}
      {!loading && !hasRows && errors.length === 0 ? (
        <p className="text-xs text-mut">No items need your attention.</p>
      ) : null}
      {hasRows ? (
        <ul className="divide-y divide-line/60 border-y border-line">
          {approvals.slice(0, NEEDS_YOU_GROUP_LIMIT).map((approval) => (
            <li key={approval.id}>
              <a
                href={subjectHref(approval, "/approvals")}
                data-testid={`needs-you-approval-${approval.id}`}
                className={ROW}
              >
                <Badge tone={approval.risk_tier}>{capitalize(approval.risk_tier)}</Badge>
                <span className={MAIN}>{`Approve: ${approval.subject_summary ?? approval.subject_type}`}</span>
                <span className={SIDE}>{memberName(members, approval.requested_by)}</span>
              </a>
            </li>
          ))}
          {counters.slice(0, NEEDS_YOU_GROUP_LIMIT).map((counter) => (
            <li key={counter.id}>
              <a
                href={`/negotiations/${counter.id}`}
                data-testid={`needs-you-counter-${counter.id}`}
                className={ROW}
              >
                <Badge tone="counter">Counter</Badge>
                <span className={MAIN}>
                  {`${counter.supplier_name ?? "Unknown supplier"} countered on ${counter.item_name ?? "unknown item"}`}
                </span>
                <span className={SIDE}>
                  {counter.owner_name ?? "unassigned"}
                </span>
              </a>
            </li>
          ))}
          {reviews.slice(0, NEEDS_YOU_GROUP_LIMIT).map((review) => (
            <li key={review.id}>
              <a
                href={subjectHref(review, "/review")}
                data-testid={`needs-you-review-${review.id}`}
                className={ROW}
              >
                <Badge tone="review">Review</Badge>
                <span className={MAIN}>
                  <span className="text-mut">{`${REVIEW_KIND_LABELS[review.kind]}: `}</span>
                  {review.subject_summary ?? review.reason}
                  {review.subject_summary === null ? null : (
                    <span className="text-mut">{` (${review.reason})`}</span>
                  )}
                </span>
                <span className={SIDE}>{review.age_days}d</span>
              </a>
            </li>
          ))}
        </ul>
      ) : null}
      {hasRows ? (
        <p className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs">
          <ViewAll count={approvals.length} href="/approvals" label="approvals" />
          <ViewAll count={counters.length} href="/negotiations" label="counters" />
          <ViewAll count={reviews.length} href="/review" label="review items" />
        </p>
      ) : null}
    </section>
  );
}

function ViewAll({
  count,
  href,
  label,
}: {
  count: number;
  href: string;
  label: string;
}): ReactElement | null {
  if (count <= NEEDS_YOU_GROUP_LIMIT) return null;
  return (
    <a
      href={href}
      className="underline"
      data-testid={`needs-you-view-all-${href.slice(1)}`}
    >
      {`View all ${String(count)} ${label}`}
    </a>
  );
}

function capitalize(value: string): string {
  return `${value.slice(0, 1).toUpperCase()}${value.slice(1)}`;
}

function Badge({
  tone,
  children,
}: {
  tone: string;
  children: string;
}): ReactElement {
  const style =
    tone === "high" || tone === "critical"
      ? "border-bad text-bad"
      : tone === "medium" || tone === "counter"
        ? "border-warn text-warn"
        : tone === "low"
          ? "border-ok text-ok"
          : "border-line text-mut";

  return (
    <span className={`inline-block w-fit border px-1.5 py-0.5 text-[10px] uppercase ${style}`}>
      {children}
    </span>
  );
}
