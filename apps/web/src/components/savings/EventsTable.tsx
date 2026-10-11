import type { ReactElement } from "react";

import type { components } from "@/api/types";
import { buttonClass } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/states";
import { StatusDot, type Tone } from "@/components/ui/status";
import { formatMoney, formatNumber, formatPrice } from "@/lib/format";
import { sourceText } from "@/lib/reasonCodes";

type SavingsEvent = components["schemas"]["SavingsEventRead"];

export type EventsTableProps = {
  events: ReadonlyArray<SavingsEvent>;
};

function displaySavings(value: string | null): ReactElement {
  if (value === null) return <span className="text-dim">-</span>;
  return <>{formatMoney(value)}</>;
}

function displayPrice(value: string | null): ReactElement {
  if (value === null) return <span className="text-dim">-</span>;
  return <>{formatPrice(value)}</>;
}

function displayReferences(event: SavingsEvent): ReactElement {
  if (event.evidence.length === 0) {
    return (
      <span className="text-[11px] text-mut">
        {sourceText(event.baseline_source)}
      </span>
    );
  }
  return (
    <div className="grid gap-1 text-[11px] text-mut">
      {event.evidence.map((item) => {
        const label = `${item.reference} ${item.date}`;
        return item.href === null ? (
          <span key={item.evidence_id}>{label}</span>
        ) : (
          <a
            key={item.evidence_id}
            href={item.href}
            title={`${item.role}, ${item.supplier_name}`}
            className="text-fg underline"
          >
            {label}
          </a>
        );
      })}
    </div>
  );
}

function statusLabel(status: SavingsEvent["status"]): string {
  return status.charAt(0).toUpperCase() + status.slice(1);
}

// Realized is done and cancelled is a dead end; every stage before them waits on a
// supplier or a later invoice, so it reads as idle, never yellow.
const STATUS_TONE: Record<SavingsEvent["status"], Tone> = {
  identified: "idle",
  asked: "idle",
  agreed: "idle",
  realized: "ok",
  cancelled: "bad",
};

export function EventsTable({ events }: EventsTableProps): ReactElement {
  if (events.length === 0) {
    return (
      <section aria-labelledby="savings-events-heading">
        <h2 id="savings-events-heading" className="text-sm font-medium">
          Savings by item
        </h2>
        <EmptyState
          title="No savings events yet."
          reason="A saving starts when an opportunity is verified, then moves to asked, agreed and realized. Try another period, or open the opportunities waiting now."
          actions={
            <a className={buttonClass("secondary", "sm")} href="/opportunities">
              See opportunities
            </a>
          }
        />
      </section>
    );
  }

  return (
    <section aria-labelledby="savings-events-heading">
      <div className="mb-3 flex items-baseline justify-between gap-4">
        <h2 id="savings-events-heading" className="text-sm font-medium">
          Savings by item
        </h2>
      </div>
      {/* Focusable so a keyboard can scroll the table sideways (axe scrollable-region-focusable). */}
      <div
        className="overflow-x-auto border border-line"
        tabIndex={0}
        aria-label="Savings events"
      >
        <table
          data-testid="savings-events-table"
          className="w-full border-collapse text-xs"
        >
          <thead>
            <tr className="border-b border-line text-left text-mut">
              <th className="whitespace-nowrap px-3 py-2 font-normal">Item</th>
              <th className="whitespace-nowrap px-3 py-2 font-normal">
                Supplier
              </th>
              <th className="whitespace-nowrap px-3 py-2 text-right font-normal">
                Baseline
              </th>
              <th className="whitespace-nowrap px-3 py-2 text-right font-normal">
                Agreed
              </th>
              <th className="whitespace-nowrap px-3 py-2 text-right font-normal">
                Realized
              </th>
              <th className="whitespace-nowrap px-3 py-2 text-right font-normal">
                Qty
              </th>
              <th className="whitespace-nowrap px-3 py-2 text-right font-normal">
                Agreed /yr
              </th>
              <th className="whitespace-nowrap px-3 py-2 text-right font-normal">
                Realized /yr
              </th>
              <th className="whitespace-nowrap px-3 py-2 font-normal">
                Status
              </th>
              <th className="whitespace-nowrap px-3 py-2 font-normal">
                Evidence
              </th>
              <th className="whitespace-nowrap px-3 py-2 font-normal">
                Approval
              </th>
            </tr>
          </thead>
          <tbody>
            {events.map((event) => (
              <tr
                key={event.id}
                data-testid={`savings-event-row-${event.id}`}
                className="border-b border-line/60 align-top last:border-b-0"
              >
                <td className="min-w-48 px-3 py-3">{event.item_name}</td>
                <td className="min-w-40 px-3 py-3">{event.supplier_name}</td>
                <td className="whitespace-nowrap px-3 py-3 text-right font-mono tabular-nums">
                  {formatPrice(event.baseline_price)}
                </td>
                <td className="whitespace-nowrap px-3 py-3 text-right font-mono tabular-nums">
                  {displayPrice(event.agreed_price)}
                </td>
                <td className="whitespace-nowrap px-3 py-3 text-right font-mono tabular-nums">
                  {displayPrice(event.realized_price)}
                </td>
                <td className="whitespace-nowrap px-3 py-3 text-right font-mono tabular-nums">
                  {formatNumber(event.quantity)}
                </td>
                <td className="whitespace-nowrap px-3 py-3 text-right font-mono tabular-nums">
                  {displaySavings(event.agreed_savings)}
                </td>
                <td className="whitespace-nowrap px-3 py-3 text-right font-mono tabular-nums">
                  {displaySavings(event.realized_savings)}
                </td>
                <td className="whitespace-nowrap px-3 py-3">
                  <StatusDot tone={STATUS_TONE[event.status]}>
                    {statusLabel(event.status)}
                  </StatusDot>
                </td>
                <td className="min-w-56 px-3 py-3">
                  {displayReferences(event)}
                </td>
                <td className="whitespace-nowrap px-3 py-3 text-[11px] text-mut">
                  {event.approval_id === null ? (
                    "-"
                  ) : (
                    <a className="text-fg underline" href="/approvals">
                      Approved
                    </a>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}
