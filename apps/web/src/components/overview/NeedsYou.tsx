import type { ReactElement } from "react";

import type { components } from "@/api/types";

type Approval = components["schemas"]["ApprovalOut"];
type Negotiation = components["schemas"]["NegotiationOut"];
type ReviewItem = components["schemas"]["ReviewItemOut"];

export function NeedsYou({
  approvals,
  counters,
  reviews,
  loading = false,
  errors = [],
}: {
  approvals: readonly Approval[];
  counters: readonly Negotiation[];
  reviews: readonly ReviewItem[];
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
          {approvals.map((approval) => (
            <li key={approval.id}>
              <a
                href={approvalHref(approval)}
                data-testid={`needs-you-approval-${approval.id}`}
                className="grid grid-cols-[4.8rem_minmax(0,1fr)_auto] items-center gap-3 py-2 text-xs hover:bg-sur"
              >
                <Badge tone={approval.risk_tier}>{capitalize(approval.risk_tier)}</Badge>
                <span>{`Approve: ${approval.subject_summary ?? approval.subject_type}`}</span>
                <span className="text-right text-mut">{approval.requested_by}</span>
              </a>
            </li>
          ))}
          {counters.map((counter) => (
            <li key={counter.id}>
              <a
                href={`/negotiations/${counter.id}`}
                data-testid={`needs-you-counter-${counter.id}`}
                className="grid grid-cols-[4.8rem_minmax(0,1fr)_auto] items-center gap-3 py-2 text-xs hover:bg-sur"
              >
                <Badge tone="counter">Counter</Badge>
                <span>
                  {`${counter.supplier_name ?? "Unknown supplier"} countered on ${counter.item_name ?? "unknown item"}`}
                </span>
                <span className="text-right text-mut">
                  {counter.owner_name ?? "unassigned"}
                </span>
              </a>
            </li>
          ))}
          {reviews.map((review) => (
            <li key={review.id}>
              <a
                href={reviewHref(review)}
                data-testid={`needs-you-review-${review.id}`}
                className="grid grid-cols-[4.8rem_minmax(0,1fr)_auto] items-center gap-3 py-2 text-xs hover:bg-sur"
              >
                <Badge tone="review">Review</Badge>
                <span>{review.subject_summary ?? review.reason}</span>
                <span className="text-right text-mut">{review.age_days}d</span>
              </a>
            </li>
          ))}
        </ul>
      ) : null}
    </section>
  );
}

function approvalHref(approval: Approval): string {
  if (approval.subject_type === "negotiation_message") {
    return `/negotiations/${approval.subject_id}`;
  }
  return `/${approval.subject_type}/${approval.subject_id}`;
}

function reviewHref(review: ReviewItem): string {
  switch (review.subject_type) {
    case "document":
      return `/documents/${review.subject_id}`;
    case "item":
    case "canonical_item":
    case "item_pack":
      return `/items/${review.subject_id}`;
    case "opportunity":
      return `/opportunities?id=${encodeURIComponent(review.subject_id)}`;
    case "negotiation":
      return `/negotiations/${review.subject_id}`;
    case "contract":
      return `/contracts/${review.subject_id}`;
    default:
      return `/${review.subject_type}/${review.subject_id}`;
  }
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
