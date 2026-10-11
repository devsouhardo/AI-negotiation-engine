import { keepPreviousData, useQueries, useQuery } from "@tanstack/react-query";
import { createFileRoute, useNavigate } from "@tanstack/react-router";
import { useEffect, useState } from "react";
import type { ReactElement } from "react";

import { isApiError } from "@/api/client";
import type { components } from "@/api/types";
import { UnmappedItems } from "@/components/items/UnmappedItems";
import { PackList } from "@/components/PackList";
import { Sparkline } from "@/components/Sparkline";
import { buttonClass } from "@/components/ui/button";
import { EmptyState, ErrorState, SkeletonRows } from "@/components/ui/states";
import { formatNumber, formatPrice } from "@/lib/format";
import { apiClient } from "@/lib/apiClient";
import { baselineText, sourceText } from "@/lib/reasonCodes";

type Item = components["schemas"]["CanonicalItemListOut"];
type PriceHistory = components["schemas"]["PriceHistory"];

const NOT_AVAILABLE = "\u2003";

function errorTitle(error: unknown): string {
  if (isApiError(error)) return error.title;
  if (error instanceof Error && error.message.trim() !== "")
    return error.message;
  return "The item list could not be loaded";
}

function missingField(title: string): ReactElement {
  return <span title={title}>{NOT_AVAILABLE}</span>;
}

type ItemsSearch = { map?: string };

export const Route = createFileRoute("/items/")({
  validateSearch: (search): ItemsSearch => {
    const next: ItemsSearch = {};
    if (typeof search.map === "string" && search.map !== "")
      next.map = search.map;
    return next;
  },
  component: ItemsPage,
});

export function ItemsPage(): ReactElement {
  const navigate = useNavigate();
  const { map: focusId } = Route.useSearch();
  const [search, setSearch] = useState("");

  useEffect(() => {
    document.title = "Items · APRON";
  }, []);

  const itemsQuery = useQuery({
    queryKey: ["items", "index", search],
    queryFn: async (): Promise<Item[]> => {
      const query =
        search === ""
          ? { limit: 200, offset: 0 }
          : { limit: 200, offset: 0, q: search };
      const { data } = await apiClient.GET("/items", { params: { query } });
      return data?.items ?? [];
    },
    // Typing a search keeps the last rows on screen instead of flashing a skeleton.
    placeholderData: keepPreviousData,
  });
  const items = itemsQuery.data ?? [];
  const historyQueries = useQueries({
    queries: items.map((item) => ({
      queryKey: ["price-history", item.id],
      queryFn: async (): Promise<PriceHistory> => {
        const { data } = await apiClient.GET("/items/{item_id}/price-history", {
          params: {
            path: { item_id: item.id },
            query: { limit: 100, offset: 0 },
          },
        });
        if (data === undefined)
          throw new Error("The API returned no price history");
        return data;
      },
    })),
  });

  return (
    <section aria-labelledby="items-heading" className="max-w-[1500px]">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 id="items-heading" className="text-lg font-semibold">
            Items
          </h1>
          <p className="mt-1 text-xs text-mut">
            Your item list. Every supplier line is matched to one of these before
            prices are compared; a pack size nobody confirmed holds its prices back.
          </p>
        </div>
        <label className="grid gap-1 text-[11px] text-mut">
          Search items
          <input
            aria-label="Search items"
            className="w-64 max-w-full rounded-md border border-line bg-bg px-2 py-1 text-xs text-fg"
            type="search"
            value={search}
            onChange={(event) => {
              setSearch(event.target.value);
            }}
          />
        </label>
      </div>

      <UnmappedItems focusId={focusId} />

      {itemsQuery.isError ? (
        <ErrorState
          message={`Couldn't load items: ${errorTitle(itemsQuery.error)}.`}
          stale={itemsQuery.data !== undefined}
          onRetry={() => void itemsQuery.refetch()}
        />
      ) : null}
      {itemsQuery.isPending ? (
        <SkeletonRows label="Loading items" columns={6} />
      ) : null}
      {itemsQuery.isSuccess && items.length === 0 ? (
        search === "" ? (
          <EmptyState
            title="No items yet."
            reason="Import your item list as a spreadsheet, or map supplier lines here as quotes and invoices arrive."
            actions={
              <a className={buttonClass("primary", "sm")} href="/documents">
                Import your item list
              </a>
            }
          />
        ) : (
          <EmptyState
            title="No items match this search."
            reason={`Nothing is named like "${search}".`}
            actions={
              <button
                type="button"
                className={buttonClass("secondary", "sm")}
                onClick={() => {
                  setSearch("");
                }}
              >
                Clear search
              </button>
            }
          />
        )
      ) : null}

      {items.length > 0 ? (
        <div className="mt-6 overflow-x-auto" tabIndex={0} aria-label="Items">
          {/* Focusable so a keyboard can scroll the table sideways (axe scrollable-region-focusable). */}
          <table className="w-full border-collapse text-xs">
            <thead>
              <tr className="border-b border-line text-left text-mut">
                <th className="py-2 pr-4 font-normal">Item</th>
                <th className="py-2 pr-4 font-normal">Unit</th>
                <th className="py-2 pr-4 font-normal">Packs</th>
                <th className="py-2 pr-4 text-right font-normal">Volume / yr</th>
                <th className="py-2 pr-4 text-right font-normal">Baseline</th>
                <th className="py-2 pr-4 font-normal">Baseline source</th>
                <th className="py-2 pr-4 font-normal">8-month trend</th>
                <th className="py-2 text-right font-normal">Suppliers</th>
              </tr>
            </thead>
            <tbody>
              {items.map((item, index) => {
                const history = historyQueries[index]?.data;
                const values =
                  history?.monthly.slice(-8).map((month) => month.median) ?? [];
                return (
                  <tr
                    key={item.id}
                    className="cursor-pointer border-b border-line/60 align-top hover:bg-line"
                    tabIndex={0}
                    onClick={() =>
                      void navigate({
                        to: "/items/$id",
                        params: { id: item.id },
                      })
                    }
                    onKeyDown={(event) => {
                      if (event.key === "Enter" || event.key === " ") {
                        event.preventDefault();
                        void navigate({
                          to: "/items/$id",
                          params: { id: item.id },
                        });
                      }
                    }}
                  >
                    <td className="py-3 pr-4">
                      <a className="underline" href={`/items/${item.id}`}>
                        {item.name}
                      </a>
                    </td>
                    <td className="whitespace-nowrap py-3 pr-4">
                      {item.base_unit}
                    </td>
                    <td className="min-w-64 py-3 pr-4">
                      <PackList
                        baseUnit={item.base_unit}
                        packs={item.packs ?? []}
                      />
                    </td>
                    <td className="py-3 pr-4 text-right">
                      {item.declared_annual_volume == null
                        ? missingField("No annual volume declared")
                        : formatNumber(item.declared_annual_volume)}
                    </td>
                    <td className="whitespace-nowrap py-3 pr-4 text-right">
                      {item.baseline == null
                        ? missingField(baselineText(item.baseline_reason ?? null))
                        : `${formatPrice(item.baseline.price)} ${item.baseline.currency}`}
                    </td>
                    <td className="py-3 pr-4">
                      {item.baseline == null ? (
                        <span className="text-mut">
                          {baselineText(item.baseline_reason ?? null)}
                        </span>
                      ) : (
                        <>
                          <div>
                            {sourceText(item.baseline.source)}{" "}
                            {item.baseline.source_reference}
                          </div>
                          <div className="text-mut">
                            {item.baseline.supplier_name}
                          </div>
                        </>
                      )}
                    </td>
                    <td className="py-3 pr-4">
                      <Sparkline values={values} />
                    </td>
                    <td className="py-3 text-right">
                      {item.supplier_count}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      ) : null}
    </section>
  );
}
