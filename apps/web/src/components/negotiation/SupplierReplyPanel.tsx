import type { ReactElement, ReactNode } from "react";

import type { components } from "@/api/types";
import { formatPrice } from "@/lib/format";

import { ClassifyReplyForm, type ClassifyReplyPayload } from "./ClassifyReplyForm";

type NegotiationMessage = components["schemas"]["NegotiationMessageOut"];

/** Sentences for the reply check codes (app/rules/reply_checks.py, app/rules/normalize.py). */
const CHECK_SENTENCE: Record<string, string> = {
  counter_price_unparseable: "The counter price could not be read as a number.",
  counter_price_not_quoted: "The counter price is not in the supplier's own words.",
  currency_unconvertible: "The reply's currency has no exchange rate.",
  accept_missing_quoted_span: "The acceptance quotes nothing from the supplier's text.",
  accept_price_missing: "The acceptance names no price.",
  accept_price_not_quoted: "The accepted price is not in the supplier's own words.",
  accept_no_reference_price: "There is no price to compare the acceptance with.",
  accept_price_mismatch: "The accepted price does not match your ask.",
  no_reference_quote: "There is no earlier quote to land the price against.",
  pack_unconfirmed: "The pack size is not confirmed.",
  tax_unknown: "It is unclear whether tax is included.",
  quantity_missing_for_freight: "A quantity is missing to spread the freight.",
  quantity_missing_for_discount: "A quantity is missing to apply the discount.",
  discount_ambiguous: "The discount is unclear.",
  non_positive_price: "The price is zero or negative.",
  fx_unavailable: "There is no exchange rate for the reply's currency.",
};

export function checkSentence(code: string): string {
  return CHECK_SENTENCE[code] ?? "APRON could not check part of this reply.";
}

/** How APRON read the reply, e.g. "a counter at 0.468". */
export function readAs(classification: Readonly<Record<string, unknown>>): string {
  const price = classification["counter_price"];
  switch (classification["kind"]) {
    case "counter":
      return typeof price === "string" ? `a counter at ${formatPrice(price)}` : "a counter";
    case "accept":
      return "an acceptance";
    case "reject":
      return "a decline";
    default:
      return "neither a yes, a no nor a counter";
  }
}

/** The supplier's words: the span the classifier quoted, else the whole reply. */
export function ReplyQuote({
  message,
  heading,
  children,
}: {
  message: NegotiationMessage;
  heading: string;
  children?: ReactNode;
}): ReactElement {
  const span = message.classification?.["quoted_span"];
  const quote = typeof span === "string" && span.trim() !== "" ? span : message.body;
  return (
    <section aria-label={heading} className="rounded-xl border border-line px-4 py-3.5 text-[12.5px]">
      <div className="mb-2.5 flex justify-between gap-3 font-mono text-[11px] text-dim">
        <h3 className="font-medium text-fg">{heading}</h3>
        <span>read by APRON, you confirm</span>
      </div>
      <blockquote className="whitespace-pre-wrap border-l-2 border-[#444] bg-sur px-2.5 py-2 font-mono text-[11.5px] text-[#ddd]">
        {quote}
      </blockquote>
      {children}
    </section>
  );
}

export type SupplierReplyPanelProps = {
  message: NegotiationMessage | null;
  reviewItemId: string | null;
  onClassify: (payload: ClassifyReplyPayload) => void;
  disabled?: boolean;
};

/**
 * SUPPLIER_RESPONSE: the reply, how APRON read it, why it needs a person (the
 * checks it failed), and the form that says how to read it instead.
 */
export function SupplierReplyPanel({
  message,
  reviewItemId,
  onClassify,
  disabled = false,
}: SupplierReplyPanelProps): ReactElement {
  const classification = message?.classification ?? null;
  if (message === null || classification === null) {
    return <p className="text-xs text-work">The supplier replied. APRON is reading it.</p>;
  }

  const rawReasons = classification["check_reasons"];
  const reasons = Array.isArray(rawReasons)
    ? rawReasons.filter((reason): reason is string => typeof reason === "string")
    : [];

  return (
    <ReplyQuote message={message} heading="Supplier replied">
      <p className="mt-2">
        Read as <b className="font-semibold">{readAs(classification)}</b>, but APRON is not sure enough to
        go on alone.
      </p>
      {reasons.length > 0 ? (
        <ul aria-label="Failed checks" className="mt-1.5 grid gap-0.5 text-xs text-mut">
          {reasons.map((reason) => (
            <li key={reason} className="grid grid-cols-[16px_1fr] gap-1.5">
              <span aria-hidden="true" className="text-need">
                !
              </span>
              {checkSentence(reason)}
            </li>
          ))}
        </ul>
      ) : null}
      <div className="mt-3">
        {reviewItemId !== null ? (
          <>
            <p className="mb-1.5 text-xs text-need">How should APRON read it?</p>
            <ClassifyReplyForm idPrefix={reviewItemId} onClassify={onClassify} disabled={disabled} />
          </>
        ) : (
          <p className="text-xs text-mut">Waiting for a person to say how to read it.</p>
        )}
      </div>
    </ReplyQuote>
  );
}
