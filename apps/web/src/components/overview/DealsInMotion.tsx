import type { ReactElement, ReactNode } from "react";

import { buttonClass } from "@/components/ui/button";
import { StatusDot } from "@/components/ui/status";
import type { Tone } from "@/components/ui/status";
import { useNow } from "@/components/ui/StepTimeline";

import { DealTrack } from "./DealTrack";
import { STAGES, STATE_TONE, STATE_WORDS, ageLabel, dealLink, dealSentence } from "./deals";
import type { Deal, DealTone } from "./deals";

// Desktop: who, track, sentence, button; the stage header shares the columns so names sit over nodes.
const COLUMNS =
  "gap-x-4 lg:grid-cols-[minmax(0,1fr)_18rem_minmax(0,1.15fr)_8rem] xl:grid-cols-[minmax(0,1fr)_21rem_minmax(0,1.15fr)_8.5rem]";
// Below lg each deal is a card without the track.
const ROW = `grid gap-y-2 rounded-lg border border-line p-3 lg:items-center lg:rounded-none lg:border-0 lg:border-b lg:px-0 lg:py-3.5 ${COLUMNS}`;

const HEADLINE: Record<DealTone, string> = {
  need: "text-fg",
  work: "text-fg",
  wait: "text-fg",
  ok: "text-ok",
};

// The phone card's status line: white "wait" reads as plain idle text.
const DOT_TONE: Record<DealTone, Tone> = { need: "need", work: "work", wait: "idle", ok: "ok" };

/** The track's stage label for one deal, e.g. "Approve, waiting on you". */
function trackLabel(deal: Deal): string {
  const stage = STAGES.find((entry) => entry.stage === deal.stage)?.label ?? deal.stage;
  return `${stage}, ${STATE_WORDS[deal.state]}`;
}

/** One row: item and supplier, the six-stage track, the sentence and its one button. */
export function DealRow({ deal, now }: { deal: Deal; now: number }): ReactElement {
  const tone = STATE_TONE[deal.state];
  const sentence = dealSentence(deal);
  const link = dealLink(deal);
  const age = ageLabel(deal.since, now);
  const sub = [
    deal.supplier_name,
    deal.round != null && (deal.stage === "negotiate" || deal.stage === "approve")
      ? `round ${deal.round.toString()}`
      : null,
  ].filter((part): part is string => part != null);

  return (
    <li className={`${ROW} animate-rise`} data-testid={`deal-${deal.key}`}>
      <div className="min-w-0">
        <StatusDot tone={DOT_TONE[tone]} className="mb-1 text-[11px] lg:hidden">
          {trackLabel(deal)}
        </StatusDot>
        <p className="truncate text-[13px]">{deal.item_name ?? "Item not mapped yet"}</p>
        {sub.length > 0 ? <p className="truncate text-[11px] text-mut">{sub.join(" · ")}</p> : null}
      </div>
      <div className="hidden lg:block">
        <DealTrack stage={deal.stage} tone={tone} label={trackLabel(deal)} />
      </div>
      <div className="min-w-0">
        <p className={`text-[13px] ${HEADLINE[tone]}`}>{sentence.headline}</p>
        <p className="text-[11px] text-dim">
          {sentence.detail}
          {deal.state === "done" ? null : ` · ${age}`}
        </p>
      </div>
      <div className="lg:text-right">
        <a
          href={link.href}
          className={buttonClass(link.variant, "sm")}
          data-testid={
            deal.action === "decide" && deal.approval_id
              ? `needs-you-approval-${deal.approval_id}`
              : `deal-action-${deal.key}`
          }
        >
          {link.label}
        </a>
      </div>
    </li>
  );
}

/** The column header lined up over the tracks: the six stage names. */
function StageHeader(): ReactElement {
  return (
    <div aria-hidden="true" className={`hidden border-b border-line pt-2 pb-1.5 lg:grid ${COLUMNS}`}>
      <span />
      <div className="grid grid-cols-6 text-center text-[10px] text-dim">
        {STAGES.map(({ stage, label }) => (
          <span key={stage}>{label}</span>
        ))}
      </div>
      <span />
      <span />
    </div>
  );
}

/** Deals in motion, most urgent first, as the API ordered them. */
export function DealsInMotion({
  deals,
  children,
}: {
  deals: readonly Deal[];
  children?: ReactNode;
}): ReactElement {
  // A text tick, not an animation: the DOM only changes when an age label does.
  const now = useNow(deals.some((deal) => deal.state !== "done"));
  return (
    <section aria-labelledby="deals-heading">
      <h2 id="deals-heading" className="text-sm font-semibold">
        Deals in motion
      </h2>
      {children}
      {deals.length > 0 ? (
        <>
          <StageHeader />
          <ul className="mt-2 grid gap-2 lg:mt-0 lg:gap-0">
            {deals.map((deal) => (
              <DealRow key={deal.key} deal={deal} now={now} />
            ))}
          </ul>
        </>
      ) : null}
    </section>
  );
}
