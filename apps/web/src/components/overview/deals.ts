import { linkOptions, type LinkOptions } from "@tanstack/react-router";

import type { components } from "@/api/types";
import type { ButtonVariant } from "@/components/ui/button";
import { formatMoney, formatNumber, formatPrice } from "@/lib/format";

export type Deal = components["schemas"]["DealOut"];
export type DealStage = Deal["stage"];

/** How the current node and the sentence read: you, APRON, someone else, or finished. */
export type DealTone = "need" | "work" | "wait" | "ok";

/** The six journey stages, left to right, as the track and its header draw them. */
export const STAGES = [
  { stage: "bring_in", label: "Bring in" },
  { stage: "check", label: "Check" },
  { stage: "find", label: "Find" },
  { stage: "negotiate", label: "Negotiate" },
  { stage: "approve", label: "Approve" },
  { stage: "prove", label: "Prove" },
] as const satisfies readonly { stage: DealStage; label: string }[];

export const STATE_TONE: Record<Deal["state"], DealTone> = {
  waiting_on_you: "need",
  issue: "need",
  ready: "wait",
  working: "work",
  waiting_on_supplier: "wait",
  waiting_on_approver: "wait",
  waiting_on_invoice: "wait",
  done: "ok",
};

/** A deal the person must move next: the phone lists these under Needs you. */
export function waitsOnYou(deal: Deal): boolean {
  return STATE_TONE[deal.state] === "need";
}

export const STATE_WORDS: Record<Deal["state"], string> = {
  waiting_on_you: "waiting on you",
  issue: "needs a look",
  ready: "ready for you",
  working: "APRON is on it",
  waiting_on_supplier: "waiting on the supplier",
  waiting_on_approver: "waiting on an approver",
  waiting_on_invoice: "waiting on an invoice",
  done: "done",
};

export type TrackNode = "done" | "current" | "todo";

/** One node per stage: everything before the deal's stage is done, its own is current. */
export function trackNodes(stage: DealStage): TrackNode[] {
  const at = STAGES.findIndex((entry) => entry.stage === stage);
  return STAGES.map((_, index) => (index < at ? "done" : index === at ? "current" : "todo"));
}

/** "2 h", "1 day", "3 days": how long the deal has sat where it is. */
export function ageLabel(since: string, now: number): string {
  const minutes = Math.floor((now - Date.parse(since)) / 60_000);
  if (Number.isNaN(minutes) || minutes < 1) return "just now";
  if (minutes < 60) return `${minutes.toString()} min`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours.toString()} h`;
  const days = Math.floor(hours / 24);
  return days === 1 ? "1 day" : `${days.toString()} days`;
}

const unit = (value: string | null | undefined): string => `${formatPrice(value ?? null)}/unit`;

function who(deal: Deal): string {
  return deal.supplier_name ?? "The supplier";
}

/** The deal's sentence: what happened, in words, with the API's numbers formatted, never computed. */
export function dealSentence(deal: Deal): { headline: string; detail: string } {
  switch (deal.event) {
    case "pack_unknown": {
      const { pack_name: pack, units_per_pack: units } = deal;
      return {
        headline:
          pack && units
            ? `Is 1 ${pack} ${formatNumber(units)} each?`
            : `How many units are in one ${pack ?? "pack"}?`,
        detail: "pack size blocks the comparison",
      };
    }
    case "tax_unknown":
      return { headline: "Is tax included in this price?", detail: "tax blocks the comparison" };
    case "item_unmapped":
      return {
        headline: "Which of your items is this?",
        detail: "an unmapped item blocks the comparison",
      };
    case "saving_found":
      return {
        headline:
          deal.identified_savings == null
            ? "A possible saving, not yet verified"
            : `Saves ${formatMoney(deal.identified_savings, deal.currency ?? undefined)}/yr, ${deal.confidence ?? "verified"}`,
        detail: "ready to negotiate",
      };
    case "ask_to_draft":
      return { headline: "Set a target and draft the ask", detail: "waiting on you" };
    case "drafting_ask":
      return { headline: "APRON is drafting the ask", detail: "drafting" };
    case "ask_drafted":
      return { headline: "The drafted ask is ready to submit", detail: "waiting on you" };
    case "decision_needed":
      return { headline: `Your decision: ask ${unit(deal.target_price)}`, detail: "waiting on you" };
    case "waiting_for_approver":
      return { headline: `Ask ${unit(deal.target_price)} waits for an approver`, detail: "not yours to decide" };
    case "ready_to_send":
      return { headline: "Approved. Send the ask from your mail app", detail: "waiting on you" };
    case "waiting_for_reply":
      return { headline: `Waiting for ${who(deal)} to reply`, detail: "ask sent" };
    case "supplier_replied":
      return { headline: `${who(deal)} replied`, detail: "waiting on you" };
    case "supplier_countered":
      return { headline: `${who(deal)} countered at ${unit(deal.counter_price)}`, detail: "waiting on you" };
    case "supplier_accepted":
      return { headline: `${who(deal)} accepted ${unit(deal.target_price)}`, detail: "close it to record the saving" };
    case "supplier_declined":
      return { headline: `${who(deal)} said no`, detail: "waiting on you" };
    case "waiting_for_invoice":
      return { headline: `Agreed ${unit(deal.agreed_price)}`, detail: "an invoice will prove it" };
    case "price_not_honoured":
      return {
        headline:
          deal.invoiced_price == null
            ? `An invoice missed the agreed ${formatPrice(deal.agreed_price ?? null)}`
            : `Invoiced ${formatPrice(deal.invoiced_price)}, you agreed ${formatPrice(deal.agreed_price ?? null)}`,
        detail: "price not honoured",
      };
    case "realized": {
      const count = deal.invoice_count ?? 0;
      return {
        headline: `${formatMoney(deal.realized_savings ?? null, deal.currency ?? undefined)} realized`,
        detail: `${count.toString()} ${count === 1 ? "invoice" : "invoices"} matched the agreed price`,
      };
    }
  }
}

/** The deal's one button: its words, its look, and the router `Link` props of the screen it opens. */
export type DealLink = { label: string; link: LinkOptions; variant: ButtonVariant };

const review = (deal: Deal): LinkOptions =>
  linkOptions({ to: "/review", search: deal.review_item_id ? { id: deal.review_item_id } : {} });
const negotiation = (deal: Deal): LinkOptions =>
  deal.negotiation_id
    ? linkOptions({ to: "/negotiations/$id", params: { id: deal.negotiation_id } })
    : linkOptions({ to: "/negotiations" });

/** The one button that moves the deal, and the screen it opens. */
export function dealLink(deal: Deal): DealLink {
  switch (deal.action) {
    case "answer_question":
      return { label: "Answer", link: review(deal), variant: "secondary" };
    case "start_negotiation":
      return {
        label: "Start negotiation",
        link: linkOptions({ to: "/opportunities", search: deal.opportunity_id ? { id: deal.opportunity_id } : {} }),
        variant: "primary",
      };
    case "open_negotiation":
      return { label: "Open", link: negotiation(deal), variant: "secondary" };
    case "decide":
      return { label: "Decide", link: negotiation(deal), variant: "need" };
    case "log_reply":
      return { label: "Log reply", link: negotiation(deal), variant: "secondary" };
    case "answer_supplier":
      return { label: "Answer", link: negotiation(deal), variant: "secondary" };
    case "close_deal":
      return { label: "Close deal", link: negotiation(deal), variant: "secondary" };
    case "add_invoice":
      return { label: "Add invoice", link: linkOptions({ to: "/documents/upload" }), variant: "secondary" };
    case "review_issue":
      return { label: "Review", link: review(deal), variant: "secondary" };
    case "view_savings":
      return { label: "Savings", link: linkOptions({ to: "/savings" }), variant: "ghost" };
  }
}

/** The deal button's test id: a decision carries its approval's, like every approval on Home. */
export function dealTestId(deal: Deal): string {
  return deal.action === "decide" && deal.approval_id
    ? `needs-you-approval-${deal.approval_id}`
    : `deal-action-${deal.key}`;
}
