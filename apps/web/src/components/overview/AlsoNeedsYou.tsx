import { Link, linkOptions, type LinkOptions } from "@tanstack/react-router";
import type { ReactElement } from "react";

import type { components } from "@/api/types";
import { buttonClass, type ButtonVariant } from "@/components/ui/button";
import { StatusDot } from "@/components/ui/status";
import { describeReview } from "@/lib/reviewKinds";
import type { ReviewKind } from "@/lib/reviewKinds";
import { subjectLinkOptions } from "@/lib/subjectLink";

import { dealLink, dealSentence, dealTestId, waitsOnYou, type Deal } from "./deals";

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
  /** Item and supplier, on a deal's card. */
  detail?: string;
  link: LinkOptions;
  action: string;
  variant: ButtonVariant;
};

/** Approvals first, then review questions, each with the screen that answers it. */
function otherRows(reviews: readonly ReviewItem[], approvals: readonly Approval[]): Row[] {
  return [
    ...approvals.map((approval) => ({
      id: approval.id,
      testId: `needs-you-approval-${approval.id}`,
      tag: { label: "Decide", tone: "need" as const },
      kind: "Approve",
      text: approval.subject_summary ?? "a purchase order",
      link: subjectLinkOptions(approval, linkOptions({ to: "/approvals" })),
      action: "Decide",
      variant: "secondary" as const,
    })),
    ...reviews.map((review) => ({
      id: review.id,
      testId: `needs-you-review-${review.id}`,
      tag: tag(review.kind),
      // The same plain question Check asks, so Home and Check read alike.
      kind: "",
      text: describeReview(review).question,
      link: linkOptions({ to: "/review", search: { id: review.id } }),
      action: "Review",
      variant: "secondary" as const,
    })),
  ];
}

/** A deal waiting on the person as a row: its button's word tags it, as in the phone mock. */
function dealRow(deal: Deal): Row {
  const { label, link, variant } = dealLink(deal);
  return {
    id: deal.key,
    testId: dealTestId(deal),
    tag: { label, tone: "need" },
    kind: "",
    text: dealSentence(deal).headline,
    detail: [deal.item_name, deal.supplier_name].filter(Boolean).join(" · "),
    link,
    action: label,
    variant,
  };
}

function AllInCheck({ count }: { count: number }): ReactElement {
  return (
    <Link to="/review" className="mt-2 inline-block text-xs text-mut underline hover:text-fg">
      {`All ${count.toString()} in Check`}
    </Link>
  );
}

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
  const rows = otherRows(reviews, approvals);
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
              <Link {...row.link} data-testid={row.testId} className={buttonClass(row.variant, "sm")}>
                {row.action}
              </Link>
            </li>
          ))}
        </ul>
      )}
      {rows.length > shown.length ? <AllInCheck count={rows.length} /> : null}
    </section>
  );
}

/**
 * The phone's one "Needs you" list (#786): deals waiting on the person in the API's order,
 * then everything else that needs them, each a card with its button. The caller leaves out
 * review items and approvals a deal already shows.
 */
export function NeedsYou({
  deals,
  reviews,
  approvals,
}: {
  deals: readonly Deal[];
  reviews: readonly ReviewItem[];
  approvals: readonly Approval[];
}): ReactElement {
  const dealRows = deals.filter(waitsOnYou).map(dealRow);
  const others = otherRows(reviews, approvals);
  const rows = [...dealRows, ...others.slice(0, ALSO_NEEDS_YOU_LIMIT)];

  return (
    <section aria-labelledby="needs-you-heading">
      <h2 id="needs-you-heading" className="text-sm font-semibold">
        Needs you <span className="font-normal text-dim">{dealRows.length + others.length}</span>
      </h2>
      {rows.length === 0 ? (
        <p className="mt-2 text-xs text-mut">Nothing waits on you.</p>
      ) : (
        <ul className="mt-2 grid gap-2">
          {rows.map((row) => (
            <li key={row.id} className="animate-rise rounded-lg border border-line p-3 text-xs">
              <StatusDot tone={row.tag.tone}>{row.tag.label}</StatusDot>
              <p className="mt-1 break-words text-[13px]">
                {row.kind === "" ? null : <span className="text-mut">{`${row.kind}: `}</span>}
                {row.text}
              </p>
              {row.detail ? <p className="truncate text-[11px] text-mut">{row.detail}</p> : null}
              <Link {...row.link} data-testid={row.testId} className={`mt-2 ${buttonClass(row.variant, "sm")}`}>
                {row.action}
              </Link>
            </li>
          ))}
        </ul>
      )}
      {others.length > ALSO_NEEDS_YOU_LIMIT ? <AllInCheck count={others.length} /> : null}
    </section>
  );
}
