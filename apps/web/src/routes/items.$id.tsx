import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { createFileRoute } from "@tanstack/react-router";
import { useEffect } from "react";
import type { ReactElement } from "react";

import { isApiError, isNotFoundError } from "@/api/client";
import type { components } from "@/api/types";
import { NotFoundState } from "@/components/NotFoundState";
import { PackList } from "@/components/PackList";
import { Sparkline } from "@/components/Sparkline";
import { buttonClass } from "@/components/ui/button";
import { EmptyState, ErrorState, Skeleton, SkeletonRows } from "@/components/ui/states";
import { StatusDot } from "@/components/ui/status";
import { apiClient } from "@/lib/apiClient";
import { formatPrice } from "@/lib/format";
import { sourceText, unresolvedText } from "@/lib/reasonCodes";
import { formatTenantDay, useTenantTimezone } from "@/lib/tenantTime";

type Item = components["schemas"]["CanonicalItemOut"];
type ItemPack = components["schemas"]["ItemPackOut"];
type PriceHistory = components["schemas"]["PriceHistory"];
type Observation = components["schemas"]["PriceHistoryObservation"];

const NOT_AVAILABLE = "\u2003";

function errorTitle(error: unknown): string {
  if (isApiError(error)) return error.title;
  if (error instanceof Error && error.message.trim() !== "")
    return error.message;
  return "The item detail could not be loaded";
}

function BackLink(): ReactElement {
  return (
    <a className="text-xs text-mut underline hover:text-fg" href="/items">
      Back to items
    </a>
  );
}

/** A price APRON is still normalizing, or one held back with its reasons in words; never a number. */
export function ObservationPrice({
  observation,
}: {
  observation: Observation;
}): ReactElement {
  if (observation.normalization_status === "pending") {
    return <StatusDot tone="work">normalizing</StatusDot>;
  }
  if (observation.normalization_status !== "normalized") {
    const reasons =
      observation.unresolved_reasons.length > 0
        ? observation.unresolved_reasons.map(unresolvedText).join(" ")
        : unresolvedText("");
    return (
      <span className="inline-grid max-w-56 justify-items-end gap-0.5 text-right">
        <StatusDot tone="bad">blocked</StatusDot>
        <span className="text-[11px] text-mut">{reasons}</span>
      </span>
    );
  }
  return (
    <span>
      {observation.normalized_unit_price === null
        ? NOT_AVAILABLE
        : formatPrice(observation.normalized_unit_price)}
    </span>
  );
}

export const Route = createFileRoute("/items/$id")({
  component: ItemDetailPage,
});

type ConfirmVariables = {
  pack: ItemPack;
  unitsPerPack: string | undefined;
};

export function ItemDetailPage(): ReactElement {
  const timezone = useTenantTimezone();
  const { id } = Route.useParams();
  const queryClient = useQueryClient();

  useEffect(() => {
    document.title = "Item · APRON";
  }, []);

  const itemQuery = useQuery({
    queryKey: ["item", id],
    queryFn: async (): Promise<Item> => {
      const { data } = await apiClient.GET("/items/{item_id}", {
        params: { path: { item_id: id } },
      });
      if (data === undefined) throw new Error("The API returned no item");
      return data;
    },
  });
  const historyQuery = useQuery({
    queryKey: ["price-history", id],
    queryFn: async (): Promise<PriceHistory> => {
      const { data } = await apiClient.GET("/items/{item_id}/price-history", {
        params: { path: { item_id: id }, query: { limit: 100, offset: 0 } },
      });
      if (data === undefined)
        throw new Error("The API returned no price history");
      return data;
    },
  });

  const confirmMutation = useMutation({
    mutationFn: async ({
      pack,
      unitsPerPack,
    }: ConfirmVariables): Promise<ItemPack> => {
      const body =
        unitsPerPack === undefined ? {} : { units_per_pack: unitsPerPack };
      const { data } = await apiClient.POST("/packs/{pack_id}/confirm", {
        params: { path: { pack_id: pack.id } },
        body,
      });
      if (data === undefined)
        throw new Error("The API returned no confirmed pack");
      return data;
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["item", id] });
      void queryClient.invalidateQueries({ queryKey: ["price-history", id] });
    },
  });

  if (itemQuery.isPending)
    return (
      <section aria-label="Item" className="max-w-6xl">
        <BackLink />
        <div role="status" aria-label="Loading item" className="mt-4">
          <div className="border-b border-line pb-4">
            <Skeleton className="mt-1 h-5 w-64 max-w-full" />
            <Skeleton className="mt-2 h-2.5 w-32" />
          </div>
          <Skeleton className="mt-6 h-2.5 w-16" />
          <Skeleton className="mt-3 h-2.5 w-48" />
          <Skeleton className="mt-8 h-2.5 w-24" />
        </div>
        <SkeletonRows label="Loading prices" columns={6} rows={4} />
      </section>
    );
  if (itemQuery.isError && itemQuery.data === undefined) {
    if (isNotFoundError(itemQuery.error)) {
      return (
        <NotFoundState
          noun="item"
          backHref="/items"
          backLabel="Back to items"
        />
      );
    }
    return (
      <section aria-label="Item" className="max-w-6xl">
        <BackLink />
        <ErrorState
          message={`Couldn't load this item: ${errorTitle(itemQuery.error)}.`}
          onRetry={() => void itemQuery.refetch()}
        />
      </section>
    );
  }
  const item = itemQuery.data;
  const history = historyQuery.data;
  const values = history?.monthly.slice(-8).map((month) => month.median) ?? [];
  const confirmingPackId = confirmMutation.isPending
    ? confirmMutation.variables.pack.id
    : undefined;

  return (
    <section aria-labelledby="item-heading" className="max-w-6xl">
      <BackLink />
      {itemQuery.isError ? (
        <ErrorState
          message={`Couldn't refresh this item: ${errorTitle(itemQuery.error)}.`}
          stale
          onRetry={() => void itemQuery.refetch()}
        />
      ) : null}
      <div className="mt-4 border-b border-line pb-4">
        <h1 id="item-heading" className="mt-1 text-lg font-semibold">
          {item.name}
        </h1>
        <p className="mt-1 text-xs text-mut">
          Base unit: {item.base_unit}
          {item.category === null ? "" : ` · ${item.category}`}
        </p>
      </div>

      <section
        aria-labelledby="item-packs-heading"
        className="mt-6 border-b border-line pb-6"
      >
        <h2
          id="item-packs-heading"
          className="text-xs font-semibold uppercase tracking-wide"
        >
          Packs
        </h2>
        <div className="mt-2">
          <PackList
            baseUnit={item.base_unit}
            confirmingPackId={confirmingPackId}
            error={
              confirmMutation.isError ? errorTitle(confirmMutation.error) : null
            }
            onConfirm={(pack, unitsPerPack) => {
              confirmMutation.mutate({ pack, unitsPerPack });
            }}
            packs={item.packs ?? []}
          />
        </div>
      </section>

      <section aria-labelledby="item-history-heading" className="mt-6">
        <div className="flex flex-wrap items-end justify-between gap-4">
          <div>
            <h2
              id="item-history-heading"
              className="text-xs font-semibold uppercase tracking-wide"
            >
              Price history
            </h2>
            <p className="mt-1 text-xs text-mut">
              The trend is the monthly median of prices APRON could turn into
              a price per {item.base_unit}.
            </p>
          </div>
          <Sparkline values={values} />
        </div>
        {historyQuery.isError ? (
          <ErrorState
            message={`Couldn't load the price history: ${errorTitle(historyQuery.error)}.`}
            stale={history !== undefined}
            onRetry={() => void historyQuery.refetch()}
          />
        ) : null}
        {historyQuery.isPending ? (
          <SkeletonRows label="Loading prices" columns={6} rows={4} />
        ) : null}
        {history !== undefined && history.observations.length === 0 ? (
          <EmptyState
            title="No prices yet."
            reason="Prices arrive from the quotes, invoices and purchase orders you upload or forward."
            actions={
              <a className={buttonClass("secondary", "sm")} href="/documents">
                Upload a document
              </a>
            }
          />
        ) : null}
        {history !== undefined && history.observations.length > 0 ? (
          <div
            className="mt-4 overflow-x-auto"
            tabIndex={0}
            aria-label="Price history"
          >
            {/* Focusable so a keyboard can scroll the table sideways (axe scrollable-region-focusable). */}
            <table className="w-full border-collapse text-xs">
              <thead>
                <tr className="border-b border-line text-left text-mut">
                  <th className="py-2 pr-4 font-normal">Observed</th>
                  <th className="py-2 pr-4 font-normal">Supplier</th>
                  <th className="py-2 pr-4 font-normal">Source</th>
                  <th className="py-2 pr-4 font-normal">Quoted</th>
                  <th className="py-2 pr-4 text-right font-normal">
                    Per {item.base_unit}
                  </th>
                  <th className="py-2 font-normal">Site</th>
                </tr>
              </thead>
              <tbody>
                {history.observations.map((observation) => (
                  <tr
                    key={observation.id}
                    className="border-b border-line/60 align-top"
                  >
                    <td className="whitespace-nowrap py-3 pr-4">
                      {formatTenantDay(observation.observed_at, timezone)}
                    </td>
                    <td className="py-3 pr-4">{observation.supplier.name}</td>
                    <td className="py-3 pr-4">
                      {sourceText(observation.source_type)}
                    </td>
                    <td className="whitespace-nowrap py-3 pr-4 font-mono">
                      {formatPrice(observation.quoted_price)} /{" "}
                      {observation.quoted_unit} {observation.currency}
                    </td>
                    <td className="py-3 pr-4 text-right">
                      <ObservationPrice observation={observation} />
                    </td>
                    <td className="py-3">
                      {observation.site?.name ?? NOT_AVAILABLE}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : null}
      </section>
    </section>
  );
}
