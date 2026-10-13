import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { useState } from "react";
import type { ReactElement, ReactNode } from "react";

import { isApiError } from "@/api/client";
import type { components } from "@/api/types";
import { PackList } from "@/components/PackList";
import { buttonClass } from "@/components/ui/button";
import { EmptyState, ErrorState, Skeleton, SkeletonRows } from "@/components/ui/states";
import { StatusDot } from "@/components/ui/status";
import { apiClient } from "@/lib/apiClient";
import { formatMoney, formatNumber, formatPrice } from "@/lib/format";
import { baselineText, sourceText, unresolvedText } from "@/lib/reasonCodes";
import { failureReason, refreshFailed } from "@/lib/staleNote";
import { formatTenantDay, useTenantTimezone } from "@/lib/tenantTime";

import { PriceChart } from "./PriceChart";
import { itemQuery, priceHistoryQuery, type Item, type ItemPack, type PriceHistory } from "./queries";
import { SameItemSuggestions } from "./SameItemSuggestions";

type Observation = components["schemas"]["PriceHistoryObservation"];
type Comparison = components["schemas"]["Comparison"];

function errorTitle(error: unknown): string {
  if (isApiError(error)) return error.title;
  return error instanceof Error && error.message !== "" ? error.message : "no answer from the server";
}

/** A price per unit as the API normalized it; one still normalizing, or one not compared with why, never a number. */
export function ObservationPrice({ observation }: { observation: Observation }): ReactElement {
  if (observation.normalization_status === "pending") return <StatusDot tone="work">normalizing</StatusDot>;
  if (observation.normalization_status !== "normalized" || observation.normalized_unit_price === null) {
    const reasons =
      observation.unresolved_reasons.length > 0
        ? observation.unresolved_reasons.map(unresolvedText).join(" ")
        : unresolvedText("");
    return (
      <span className="inline-grid max-w-56 justify-items-end gap-0.5 text-right">
        <StatusDot tone="need">not compared</StatusDot>
        <span className="whitespace-normal text-[11px] text-dim">{reasons}</span>
      </span>
    );
  }
  return <span className="font-mono">{formatPrice(observation.normalized_unit_price)}</span>;
}

/** One headline figure: the API's number, and where it came from in words. */
function Kpi({ label, value, note }: { label: string; value: ReactNode; note: ReactNode }): ReactElement {
  return (
    <div className="bg-bg px-3 py-2.5">
      <dt className="text-[10.5px] text-mut">{label}</dt>
      <dd className="mt-0.5 font-mono text-[15px] font-semibold tracking-tight">{value}</dd>
      <dd className="text-[10.5px] text-dim">{note}</dd>
    </div>
  );
}

const NONE = <span className="font-sans text-sm font-normal text-dim">none</span>;

function Section({ title, note, children }: { title: string; note: string; children: ReactNode }): ReactElement {
  const id = `item-section-${title.toLowerCase().replaceAll(" ", "-")}`;
  return (
    <section aria-labelledby={id} className="mt-[18px]">
      <h3 id={id} className="flex items-baseline justify-between gap-3 border-b border-line pb-1.5 text-[12.5px] font-semibold">
        {title}
        <span className="text-right text-[11px] font-normal text-dim">{note}</span>
      </h3>
      {children}
    </section>
  );
}

function bestNote(comparison: Comparison): string {
  const best = comparison.best;
  if (best !== null) return [best.supplier.name, best.quote_reference].filter((part) => part !== null).join(" · ");
  if (comparison.baseline === null) return "needs a baseline to beat";
  return comparison.best_reason === "no_cheaper_comparable_quote" ? "no quote below the baseline" : "no comparable quote yet";
}

/** Suppliers with a price quoted in each pack, by pack id: who waits on an unconfirmed pack. */
function suppliersByPack(history: PriceHistory | undefined): Map<string, string[]> {
  const byPack = new Map<string, string[]>();
  for (const observation of history?.observations ?? []) {
    if (observation.pack === null) continue;
    const names = byPack.get(observation.pack.id) ?? [];
    if (!names.includes(observation.supplier.name)) byPack.set(observation.pack.id, [...names, observation.supplier.name]);
  }
  return byPack;
}

/** Placeholder in the record's shape: title, four figures, two sections. */
function DetailSkeleton(): ReactElement {
  return (
    <div role="status" aria-label="Loading item" className="px-5 py-4">
      <Skeleton className="h-4 w-64 max-w-full" />
      <Skeleton className="mt-2 h-2.5 w-32" />
      <div className="mt-3.5 grid grid-cols-2 gap-3 rounded-[10px] border border-line p-3 sm:grid-cols-4">
        {[0, 1, 2, 3].map((cell) => (
          <div key={cell}>
            <Skeleton className="h-2 w-16" />
            <Skeleton className="mt-2 h-3.5 w-12" />
          </div>
        ))}
      </div>
      <Skeleton className="mt-6 h-2.5 w-20" />
      <Skeleton className="mt-3 h-2.5 w-56" />
      <SkeletonRows label="Loading prices" columns={5} rows={3} />
    </div>
  );
}

function RenameForm({ item, onDone }: { item: Item; onDone: () => void }): ReactElement {
  const queryClient = useQueryClient();
  const [name, setName] = useState(item.name);
  const rename = useMutation({
    mutationFn: async (next: string): Promise<void> => {
      // PUT replaces the declared volume too, so the current one is sent back unchanged.
      await apiClient.PUT("/items/{item_id}", {
        params: { path: { item_id: item.id } },
        body: { name: next, declared_annual_volume: item.declared_annual_volume ?? null },
      });
    },
    onSuccess: async () => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["item", item.id] }),
        queryClient.invalidateQueries({ queryKey: ["items"] }),
      ]);
      onDone();
    },
  });
  const trimmed = name.trim();
  return (
    <form
      className="grid min-w-0 flex-1 gap-1"
      onSubmit={(event) => {
        event.preventDefault();
        if (trimmed !== "" && trimmed !== item.name) rename.mutate(trimmed);
      }}
    >
      <div className="flex flex-wrap items-center gap-2">
        <input
          aria-label="Item name"
          className="min-w-0 flex-1 rounded-md border border-line bg-bg px-2 py-1 text-sm text-fg focus:border-fg focus:outline-none"
          value={name}
          onChange={(event) => {
            setName(event.target.value);
          }}
          disabled={rename.isPending}
        />
        <button type="submit" className={buttonClass("primary", "sm")} disabled={rename.isPending || trimmed === "" || trimmed === item.name}>
          Save
        </button>
        <button type="button" className={buttonClass("ghost", "sm")} onClick={onDone} disabled={rename.isPending}>
          Cancel
        </button>
      </div>
      {rename.isError ? <p className="text-[11.5px] text-bad">Not saved: {errorTitle(rename.error)}</p> : null}
    </form>
  );
}

/**
 * One item beside the list: its baseline with the evidence behind it, the best price now,
 * volume and suppliers; packs to confirm with the input beside Confirm; the monthly median
 * against the baseline and the prices behind it; and supplier lines that may be this item.
 * Every number is the API's (golden rule 2).
 */
export function ItemDetail({ id }: { id: string }): ReactElement {
  const timezone = useTenantTimezone();
  const queryClient = useQueryClient();
  const [renaming, setRenaming] = useState(false);
  const itemResult = useQuery(itemQuery(id));
  const loaded = itemResult.data !== undefined;
  const history = useQuery(priceHistoryQuery(id));
  // Same key as the comparison screen. Waits for the item, so a missing id asks nothing else.
  const comparison = useQuery({
    queryKey: ["comparison", null, id],
    enabled: loaded,
    queryFn: async (): Promise<Comparison> => {
      const { data } = await apiClient.GET("/compare", { params: { query: { canonical_item_id: id } } });
      if (data === undefined) throw new Error("The API returned no comparison");
      return data;
    },
  });
  const confirm = useMutation({
    mutationFn: async ({ pack, units }: { pack: ItemPack; units: string }): Promise<void> => {
      await apiClient.POST("/packs/{pack_id}/confirm", {
        params: { path: { pack_id: pack.id } },
        body: { units_per_pack: units },
      });
    },
    onSuccess: async () => {
      await Promise.all(
        [["item", id], ["items"], ["price-history", id], ["comparison"], ["review"]].map((queryKey) =>
          queryClient.invalidateQueries({ queryKey }),
        ),
      );
    },
  });

  const item = itemResult.data;
  if (item === undefined) {
    if (itemResult.isError)
      return (
        <div className="px-5 py-4">
          <ErrorState
            message={`Couldn't load this item: ${failureReason(itemResult.error)}.`}
            onRetry={() => void itemResult.refetch()}
          />
        </div>
      );
    return <DetailSkeleton />;
  }

  const unit = item.base_unit;
  const baseline = item.baseline ?? null;
  const compared = comparison.data;
  const observations = history.data?.observations ?? [];
  const months = history.data?.monthly.slice(-8) ?? [];

  return (
    <article aria-label={item.name} className="px-5 py-4" data-testid="item-detail">
      {itemResult.isError ? (
        <ErrorState
          message={refreshFailed("this item", itemResult.error, itemResult.dataUpdatedAt, timezone)}
          onRetry={() => void itemResult.refetch()}
        />
      ) : null}
      <div className="flex items-start justify-between gap-3">
        {renaming ? (
          <RenameForm
            item={item}
            onDone={() => {
              setRenaming(false);
            }}
          />
        ) : (
          <>
            <div className="min-w-0">
              <h2 id="item-heading" className="text-base font-semibold">
                {item.name}
              </h2>
              <p className="mt-0.5 text-xs text-mut">
                Priced per {unit}
                {item.category === null ? "" : ` · ${item.category}`}
              </p>
            </div>
            <button
              type="button"
              className={buttonClass("secondary", "sm")}
              onClick={() => {
                setRenaming(true);
              }}
            >
              Rename
            </button>
          </>
        )}
      </div>

      {/* The 1px gaps over a line-colored ground draw the rules between the figures. */}
      <dl className="mt-3.5 grid grid-cols-2 gap-px overflow-hidden rounded-[10px] border border-line bg-line sm:grid-cols-4">
        <Kpi
          label="Baseline"
          value={baseline === null ? NONE : formatPrice(baseline.price)}
          note={
            baseline === null
              ? baselineText(item.baseline_reason ?? null)
              : `${baseline.currency} ${unit} · ${baseline.source_reference}, ${baseline.supplier_name}, ${formatTenantDay(baseline.observed_at, timezone)}`
          }
        />
        <Kpi
          label="Best price now"
          value={
            compared === undefined ? (
              comparison.isError ? NONE : <Skeleton className="mt-1 h-3.5 w-12" />
            ) : compared.best?.normalized != null ? (
              formatPrice(compared.best.normalized.landed_unit_price)
            ) : (
              NONE
            )
          }
          note={compared === undefined ? (comparison.isError ? "couldn't load the comparison" : "") : bestNote(compared)}
        />
        <Kpi
          label="Volume a year"
          value={item.declared_annual_volume == null ? NONE : formatNumber(item.declared_annual_volume)}
          note={item.declared_annual_volume == null ? "not declared" : "declared"}
        />
        <Kpi
          label="Suppliers"
          value={String(item.supplier_count)}
          note={compared === undefined ? "" : `${String(compared.rows.filter((row) => row.status === "comparable").length)} comparable`}
        />
      </dl>

      <Section title="Packs" note="a price is compared only once its pack size is confirmed">
        <PackList
          packs={item.packs ?? []}
          baseUnit={unit}
          timezone={timezone}
          suppliersByPack={suppliersByPack(history.data)}
          confirming={confirm.isPending ? confirm.variables.pack.id : undefined}
          error={confirm.isError ? { packId: confirm.variables.pack.id, message: errorTitle(confirm.error) } : null}
          onConfirm={(pack, units) => {
            confirm.mutate({ pack, units });
          }}
        />
      </Section>

      <Section
        title="Price history"
        note={`monthly median per ${unit}${compared === undefined ? "" : `, ${compared.currency}`}`}
      >
        {history.isError ? (
          <ErrorState
            message={
              history.data === undefined
                ? `Couldn't load the price history: ${failureReason(history.error)}.`
                : refreshFailed("the price history", history.error, history.dataUpdatedAt, timezone)
            }
            onRetry={() => void history.refetch()}
          />
        ) : null}
        {history.isPending ? <SkeletonRows label="Loading prices" columns={5} rows={4} /> : null}
        {history.data !== undefined && observations.length === 0 ? (
          <EmptyState
            title="No prices yet."
            reason="Prices arrive from the quotes, invoices and purchase orders you upload or forward."
            actions={
              <Link className={buttonClass("secondary", "sm")} to="/documents">
                Add documents
              </Link>
            }
          />
        ) : null}
        {months.length > 0 ? <PriceChart months={months} baseline={baseline?.price ?? null} unit={unit} /> : null}
        {observations.length > 0 ? (
          <div className="mt-2 overflow-x-auto" tabIndex={0} aria-label="Prices behind the chart">
            {/* Focusable so a keyboard can scroll the table sideways (axe scrollable-region-focusable). */}
            <table className="w-full border-collapse text-xs">
              <thead>
                <tr className="border-b border-line text-left text-[10.5px] text-dim">
                  <th className="py-1.5 pr-2.5 font-medium">Seen</th>
                  <th className="py-1.5 pr-2.5 font-medium">Supplier</th>
                  <th className="py-1.5 pr-2.5 font-medium">From</th>
                  <th className="py-1.5 pr-2.5 font-medium">Quoted</th>
                  <th className="py-1.5 text-right font-medium">Per {unit}</th>
                </tr>
              </thead>
              <tbody>
                {observations.map((observation) => (
                  <tr key={observation.id} className="border-b border-[#191919] align-top">
                    <td className="whitespace-nowrap py-2 pr-2.5 text-dim">{formatTenantDay(observation.observed_at, timezone)}</td>
                    <td className="py-2 pr-2.5">{observation.supplier.name}</td>
                    <td className="py-2 pr-2.5 text-mut">{sourceText(observation.source_type)}</td>
                    <td className="whitespace-nowrap py-2 pr-2.5 font-mono text-mut">
                      {formatMoney(observation.quoted_price, observation.currency)} / {observation.quoted_unit}
                    </td>
                    <td className="whitespace-nowrap py-2 text-right">
                      <ObservationPrice observation={observation} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : null}
      </Section>

      <SameItemSuggestions itemId={id} />
    </article>
  );
}
