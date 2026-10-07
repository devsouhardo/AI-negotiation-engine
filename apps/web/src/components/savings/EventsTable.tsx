import type { ReactElement } from "react";

import type { components } from "@/api/types";
import { formatPrice, formatSavings, formatThousands } from "@/lib/format";

type SavingsEvent = components["schemas"]["SavingsEventRead"];

export type EventsTableProps = {
  events: ReadonlyArray<SavingsEvent>;
};

function displaySavings(value: string | null): ReactElement {
  if (value === null) return <span className="text-dim">-</span>;
  return <>{formatSavings(value).replace(/\.0+$/u, "")}</>;
}

function displayPrice(value: string | null): ReactElement {
  if (value === null) return <span className="text-dim">-</span>;
  return <>{formatPrice(value)}</>;
}

function displayReferences(event: SavingsEvent): ReactElement {
  if (event.evidence.length === 0) {
    return <span className="text-[11px] text-mut">{event.baseline_source}</span>;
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

function statusClass(status: SavingsEvent["status"]): string {
  if (status === "realized") return "border-ok text-ok";
  if (status === "agreed") return "border-warn text-warn";
  if (status === "cancelled") return "border-bad text-bad";
  return "border-line text-mut";
}

export function EventsTable({ events }: EventsTableProps): ReactElement {
  if (events.length === 0) {
    return (
      <section aria-labelledby="savings-events-heading">
        <h2 id="savings-events-heading" className="mb-3 text-sm font-medium">
          SavingsEvents
        </h2>
        <p className="border border-line bg-sur p-4 text-xs text-mut">
          No savings events yet. Opportunities create them when verified.
        </p>
      </section>
    );
  }

  return (
    <section aria-labelledby="savings-events-heading">
      <div className="mb-3 flex items-baseline justify-between gap-4">
        <h2 id="savings-events-heading" className="text-sm font-medium">
          SavingsEvents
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
              <th className="whitespace-nowrap px-3 py-2 font-normal">ID</th>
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
                <td className="whitespace-nowrap px-3 py-3 font-mono text-[11px] text-mut">
                  {event.id}
                </td>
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
                  {formatThousands(event.quantity)}
                </td>
                <td className="whitespace-nowrap px-3 py-3 text-right font-mono tabular-nums">
                  {displaySavings(event.agreed_savings)}
                </td>
                <td className="whitespace-nowrap px-3 py-3 text-right font-mono tabular-nums">
                  {displaySavings(event.realized_savings)}
                </td>
                <td className="whitespace-nowrap px-3 py-3">
                  <span
                    className={`border px-1.5 py-0.5 text-[10px] ${statusClass(event.status)}`}
                  >
                    {statusLabel(event.status)}
                  </span>
                </td>
                <td className="min-w-56 px-3 py-3">
                  {displayReferences(event)}
                </td>
                <td className="whitespace-nowrap px-3 py-3 font-mono text-[11px] text-mut">
                  {event.approval_id ?? "-"}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}
