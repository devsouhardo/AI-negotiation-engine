import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import type { ReactElement } from "react";

import { Sparkline } from "@/components/Sparkline";
import { buttonClass } from "@/components/ui/button";
import { StatusDot } from "@/components/ui/status";
import { ErrorState, Skeleton } from "@/components/ui/states";
import { formatMoney, formatPrice } from "@/lib/format";
import { sourceText, unresolvedText } from "@/lib/reasonCodes";
import { failureReason, refreshFailed } from "@/lib/staleNote";
import { formatTenantDay, useTenantTimezone } from "@/lib/tenantTime";

import { supplierPricesQuery, type SupplierPrice } from "./queries";
import { Section } from "./Section";

const PACK_REASONS: ReadonlySet<string> = new Set(["pack_unconfirmed", "pack_unresolved"]);

/** The price waits for a person to confirm its pack size; nothing is compared until then. */
export function needsPack(price: SupplierPrice): boolean {
  return price.unresolved_reasons.some((reason) => PACK_REASONS.has(reason));
}

/** Per base unit as stored, or what holds the number back; the browser never derives one. */
function PerUnit({ price }: { price: SupplierPrice }): ReactElement {
  if (price.normalization_status === "normalized" && price.normalized_unit_price !== null) {
    return (
      <span className="font-mono">
        {formatPrice(price.normalized_unit_price)} {price.base_unit}
      </span>
    );
  }
  if (price.normalization_status === "pending") return <StatusDot tone="work">normalizing</StatusDot>;
  if (needsPack(price)) return <StatusDot tone="need">pack size not confirmed</StatusDot>;
  return (
    <span className="inline-grid justify-items-end gap-0.5">
      <StatusDot tone="bad">not compared</StatusDot>
      <span className="text-[11px] text-mut">
        {(price.unresolved_reasons.length > 0 ? price.unresolved_reasons : [""]).map(unresolvedText).join(" ")}
      </span>
    </span>
  );
}

/** "Prices from <supplier>": each item's latest price as quoted, per unit, and its trend. */
export function SupplierPrices({
  supplierId,
  supplierName,
}: {
  supplierId: string;
  supplierName: string;
}): ReactElement {
  const timezone = useTenantTimezone();
  const query = useQuery(supplierPricesQuery(supplierId));
  const prices = query.data ?? [];

  return (
    <Section title={`Prices from ${supplierName}`} note={query.data === undefined ? undefined : prices.length}>
      {query.isError ? (
        <ErrorState
          message={
            query.data === undefined
              ? `Couldn't load prices: ${failureReason(query.error)}.`
              : refreshFailed("prices", query.error, query.dataUpdatedAt, timezone)
          }
          onRetry={() => void query.refetch()}
        />
      ) : null}
      {query.isPending ? (
        <div role="status" aria-label="Loading prices" className="grid gap-2 py-2.5">
          <Skeleton className="h-2.5 w-4/5" />
          <Skeleton className="h-2.5 w-3/5" />
        </div>
      ) : null}
      {query.data !== undefined && prices.length === 0 ? (
        <p className="py-2 text-mut">
          No prices from this supplier yet. They arrive from the quotes, invoices and purchase orders you upload or
          forward.
        </p>
      ) : null}
      {prices.length > 0 ? (
        <div className="overflow-x-auto" tabIndex={0} aria-label={`Prices from ${supplierName}`}>
          <table className="w-full min-w-[560px] border-collapse">
            <thead>
              <tr className="border-b border-line text-left text-[10.5px] text-dim">
                <th className="py-1.5 pr-2.5 font-medium">Item</th>
                <th className="py-1.5 pr-2.5 font-medium">Last quoted</th>
                <th className="py-1.5 pr-2.5 text-right font-medium">Per unit</th>
                <th className="py-1.5 font-medium">Trend</th>
              </tr>
            </thead>
            <tbody>
              {prices.map((price) => (
                <tr key={price.canonical_item_id} className="border-b border-[#191919] align-top">
                  <td className="py-2 pr-2.5">
                    <Link to="/items/$id" params={{ id: price.canonical_item_id }} className="hover:underline">
                      {price.item_name}
                    </Link>
                    <span className="block text-[11px] text-dim">
                      {sourceText(price.source_type)} · {formatTenantDay(price.observed_at, timezone)}
                    </span>
                  </td>
                  <td className="whitespace-nowrap py-2 pr-2.5 font-mono text-mut">
                    {formatMoney(price.quoted_price, price.currency)} / {price.pack?.pack_name ?? price.quoted_unit}
                  </td>
                  <td className="py-2 pr-2.5 text-right">
                    <PerUnit price={price} />
                  </td>
                  <td className="py-2">
                    {needsPack(price) ? (
                      <Link
                        to="/items/$id"
                        params={{ id: price.canonical_item_id }}
                        className={buttonClass("secondary", "sm")}
                      >
                        Confirm pack
                      </Link>
                    ) : price.trend.length > 1 ? (
                      <span className="text-mut">
                        <Sparkline values={price.trend} label={`${price.item_name}, monthly price per ${price.base_unit}`} />
                      </span>
                    ) : null}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
    </Section>
  );
}
