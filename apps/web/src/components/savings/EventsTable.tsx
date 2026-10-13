import { Link } from "@tanstack/react-router";
import type { ReactElement } from "react";

import type { components } from "@/api/types";
import { StatusDot, type Tone } from "@/components/ui/status";
import { formatMoney, formatNumber, formatPrice } from "@/lib/format";
import { sourceText } from "@/lib/reasonCodes";
import { formatTenantDay } from "@/lib/tenantTime";

type SavingsEvent = components["schemas"]["SavingsEventRead"];

export type EventsTableProps = {
  events: ReadonlyArray<SavingsEvent>;
  timezone: string | undefined;
};

const STAGES = ["identified", "asked", "agreed", "realized"] as const;
const REACHED_AT = {
  identified: "identified_at",
  asked: "asked_at",
  agreed: "agreed_at",
  realized: "realized_at",
} as const;

// Realized is done and cancelled is a dead end; every stage before them waits on a
// supplier or a later invoice, so it reads as idle, never yellow.
const STATUS_TONE: Record<SavingsEvent["status"], Tone> = {
  identified: "idle",
  asked: "idle",
  agreed: "idle",
  realized: "ok",
  cancelled: "bad",
};

type DotState = "done" | "current" | "realized" | "todo";

const DOT: Record<DotState, string> = {
  done: "border-[#7a7a7a] bg-[#7a7a7a]",
  current: "border-fg bg-bg",
  realized: "border-ok bg-ok",
  todo: "border-[#3a3a3a] bg-bg",
};

const label = (status: string): string => status.charAt(0).toUpperCase() + status.slice(1);

/** Each stage's dot: the stage the saving is at, the ones it passed, the ones still ahead. */
function track(event: SavingsEvent): DotState[] {
  return STAGES.map((stage) => {
    if (event.status === stage) return stage === "realized" ? "realized" : "current";
    return event[REACHED_AT[stage]] === null ? "todo" : "done";
  });
}

function Track({ event }: { event: SavingsEvent }): ReactElement {
  const reached = STAGES.filter((stage) => event[REACHED_AT[stage]] !== null);
  return (
    <span
      role="img"
      aria-label={reached.length === 0 ? "No stage reached" : `Reached ${reached.join(", ")}`}
      className="inline-flex items-center"
    >
      {track(event).map((state, index) => (
        <span
          // Stages are positional and never reorder.
          key={index}
          data-state={state}
          className={`relative block size-[9px] rounded-full border-[1.5px] ${DOT[state]} ${index > 0 ? "ml-2.5" : ""}`}
        >
          {index > 0 ? (
            <span
              aria-hidden="true"
              className={`absolute right-[7.5px] top-[2.25px] h-[1.5px] w-[11px] ${state === "todo" ? "bg-[#2a2a2a]" : "bg-[#7a7a7a]"}`}
            />
          ) : null}
        </span>
      ))}
    </span>
  );
}

/** The stage's own yearly figure: what was found, then what was agreed, then what an invoice showed. */
function saving(event: SavingsEvent): string | null {
  if (event.status === "realized") return event.realized_savings;
  if (event.status === "agreed") return event.agreed_savings;
  return event.identified_savings;
}

function Saving({ event }: { event: SavingsEvent }): ReactElement {
  const value = saving(event);
  if (value === null) return <span className="text-dim">none</span>;
  return <span className={event.status === "realized" ? "text-ok" : ""}>{formatMoney(value)}</span>;
}

function Price({ value }: { value: string | null }): ReactElement {
  return value === null ? <span className="text-dim">none</span> : <>{formatPrice(value)}</>;
}

function Evidence({ event }: { event: SavingsEvent }): ReactElement {
  if (event.evidence.length === 0) {
    return <span className="text-mut">{sourceText(event.baseline_source)}</span>;
  }
  return (
    <span className="leading-5">
      {event.evidence.map((item, index) => {
        const text = `${item.reference} ${item.date}`;
        return (
          <span key={item.evidence_id}>
            {index > 0 ? ", " : null}
            {item.href === null ? (
              text
            ) : (
              <Link
                to={item.href}
                title={`${item.role}, ${item.supplier_name}`}
                className="underline decoration-[#555] underline-offset-2 hover:decoration-fg"
              >
                {text}
              </Link>
            )}
          </span>
        );
      })}
    </span>
  );
}

const plural = (count: number, word: string): string => `${String(count)} ${word}${count === 1 ? "" : "s"}`;

/** The phone card's price line: "4.850 to 4.680 · seen on 3 invoices", "Asked Oct 12, 2026 · 4.700 to 4.550"
 *  or "Identified Oct 12, 2026 · 0.520 to 0.488", the price it was found at. */
function priceMove(event: SavingsEvent, timezone: string | undefined): string {
  const latest = event.realized_price ?? event.agreed_price ?? event.target_price ?? event.found_price;
  // A saving with no later price (an anomaly, or one with no linked opportunity) names the baseline alone.
  const move =
    latest === null
      ? `baseline ${formatPrice(event.baseline_price)}`
      : `${formatPrice(event.baseline_price)} to ${formatPrice(latest)}`;
  if (event.status === "realized") return `${move} · seen on ${plural(event.invoice_ids.length, "invoice")}`;
  const at = event.status === "cancelled" ? null : event[REACHED_AT[event.status]];
  return `${label(event.status)}${at === null ? "" : ` ${formatTenantDay(at, timezone)}`} · ${move}`;
}

const TH = "whitespace-nowrap py-2 pr-2.5 text-[10.5px] font-medium text-dim";
const TD = "py-2 pr-2.5 align-top";
const NUM = "whitespace-nowrap py-2 pr-2.5 text-right align-top font-mono tabular-nums";

/**
 * Savings by item: a table from md up, a card per saving on a phone. Each saving shows its
 * track across the four stages and the figure its own stage reached.
 */
export function EventsTable({ events, timezone }: EventsTableProps): ReactElement {
  return (
    <section aria-labelledby="savings-events-heading">
      <div className="flex items-baseline justify-between border-b border-line pb-1.5">
        <h2 id="savings-events-heading" className="text-[12.5px] font-semibold">
          Savings by item
        </h2>
        <span className="text-[11px] text-dim">{events.length}</span>
      </div>
      {/* Focusable so a keyboard can scroll the table sideways (axe scrollable-region-focusable). */}
      <div className="hidden overflow-x-auto md:block" tabIndex={0} aria-label="Savings events">
        <table data-testid="savings-events-table" className="w-full border-collapse text-xs">
          <thead>
            <tr className="border-b border-line text-left">
              <th className={TH}>Item</th>
              <th className={TH}>Stage</th>
              <th className={`${TH} text-right`}>Baseline</th>
              <th className={`${TH} text-right`}>Agreed</th>
              <th className={`${TH} text-right`}>Invoiced</th>
              <th className={`${TH} text-right`}>Qty a year</th>
              <th className={`${TH} text-right`}>Saving a year</th>
              <th className={TH}>Evidence</th>
              <th className={TH}>Approved by</th>
            </tr>
          </thead>
          <tbody>
            {events.map((event) => (
              <tr
                key={event.id}
                data-testid={`savings-event-row-${event.id}`}
                className="border-b border-[#191919] last:border-b-0"
              >
                <td className={`${TD} min-w-44`}>
                  <div className="font-medium">{event.item_name}</div>
                  <div className="text-[11px] text-dim">{event.supplier_name}</div>
                </td>
                <td className={`${TD} whitespace-nowrap`}>
                  <Track event={event} />
                  <div className="mt-1">
                    <StatusDot tone={STATUS_TONE[event.status]}>{label(event.status)}</StatusDot>
                  </div>
                </td>
                <td className={NUM}>{formatPrice(event.baseline_price)}</td>
                <td className={NUM}>
                  <Price value={event.agreed_price} />
                </td>
                <td className={NUM}>
                  <Price value={event.realized_price} />
                </td>
                <td className={NUM}>{formatNumber(event.quantity)}</td>
                <td className={NUM}>
                  <Saving event={event} />
                </td>
                <td className={`${TD} min-w-48`}>
                  <Evidence event={event} />
                </td>
                <td className={`${TD} whitespace-nowrap text-mut`}>
                  {event.approved_by ?? <span className="text-dim">none</span>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <ul className="md:hidden">
        {events.map((event) => (
          <li
            key={event.id}
            data-testid={`savings-event-card-${event.id}`}
            className="mt-2.5 rounded-xl border border-line px-3 py-2.5 text-xs"
          >
            <div className="font-medium">{event.item_name}</div>
            <div className="text-dim">{event.supplier_name}</div>
            <div className="mt-2 flex items-center justify-between gap-3">
              <Track event={event} />
              <span className="font-mono tabular-nums">
                <Saving event={event} />
              </span>
            </div>
            <div className="mt-1 text-[11px] text-dim">{priceMove(event, timezone)}</div>
          </li>
        ))}
      </ul>
    </section>
  );
}
