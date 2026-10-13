import { keepPreviousData, useQueries, useQuery } from "@tanstack/react-query";
import { Link, useNavigate, useParams } from "@tanstack/react-router";
import { useEffect, useState } from "react";
import type { ReactElement } from "react";

import { isNotFoundError } from "@/api/client";
import { NotFoundState } from "@/components/NotFoundState";
import { Sparkline } from "@/components/Sparkline";
import { buttonClass } from "@/components/ui/button";
import { FilterTabs } from "@/components/ui/FilterTabs";
import { ListDetail } from "@/components/ui/ListDetail";
import { EmptyState, ErrorState, Skeleton } from "@/components/ui/states";
import { StatusDot } from "@/components/ui/status";
import { formatPrice } from "@/lib/format";
import { baselineText } from "@/lib/reasonCodes";
import { failureReason, refreshFailed } from "@/lib/staleNote";
import { useTenantTimezone } from "@/lib/tenantTime";

import { ItemDetail } from "./ItemDetail";
import { itemQuery, itemsQuery, priceHistoryQuery, unmappedQuery, type Item } from "./queries";

type Filter = "packs" | "no_baseline";

const FILTERS: Record<Filter, { label: string; keep: (item: Item) => boolean; empty: string }> = {
  packs: {
    label: "Packs to confirm",
    keep: (item) => (item.packs ?? []).some((pack) => !pack.confirmed),
    empty: "No pack is waiting to be confirmed.",
  },
  no_baseline: { label: "No baseline", keep: (item) => item.baseline == null, empty: "Every item has a baseline." },
};

const COLUMNS = "grid grid-cols-[minmax(0,1fr)_70px_64px_26px] items-start gap-x-2.5";

function count(n: number, one: string, many: string): string {
  return `${String(n)} ${n === 1 ? one : many}`;
}

/** The row's sub-line: packs waiting on a person, or how the item is priced once they are all confirmed. */
function PackLine({ item }: { item: Item }): ReactElement {
  const packs = item.packs ?? [];
  const waiting = packs.filter((pack) => !pack.confirmed);
  const unknown = waiting.filter((pack) => pack.units_per_pack === null).length;
  const toConfirm = waiting.length - unknown;
  if (waiting.length === 0) return <>{`per ${item.base_unit}${packs.length > 0 ? " · packs confirmed" : ""}`}</>;
  return (
    <>
      {toConfirm > 0 ? <StatusDot tone="need">{count(toConfirm, "pack to confirm", "packs to confirm")}</StatusDot> : null}
      {unknown > 0 ? <StatusDot tone="need">{unknown === 1 ? "size unknown" : `${String(unknown)} sizes unknown`}</StatusDot> : null}
    </>
  );
}

/** The list's shape while it loads: tabs, the column heads, five rows. */
function ListSkeleton(): ReactElement {
  return (
    <div role="status" aria-label="Loading items">
      {[0, 1, 2, 3, 4].map((row) => (
        <div key={row} className={`${COLUMNS} border-b border-[#161616] px-4 py-2.5`}>
          <span>
            <Skeleton className={`h-2.5 ${row % 2 === 0 ? "w-3/5" : "w-4/5"}`} />
            <Skeleton className="mt-1.5 h-2 w-2/5" />
          </span>
          <Skeleton className="ml-auto h-2.5 w-10" />
        </div>
      ))}
    </div>
  );
}

/**
 * Items: the list with each item's baseline, trend and suppliers, and the selected item
 * beside it. /items and /items/$id both render this one component, so selecting a row keeps
 * the search and filter; on a phone the record replaces the list. Supplier lines with no
 * item are counted here and matched in Check, one question at a time.
 */
export function ItemsPage(): ReactElement {
  const { id: selected } = useParams({ strict: false });
  const navigate = useNavigate();
  const timezone = useTenantTimezone();
  const [search, setSearch] = useState("");
  const [filter, setFilter] = useState<Filter | undefined>(undefined);

  useEffect(() => {
    document.title = "Items · APRON";
  }, []);

  const all = useQuery(itemsQuery(""));
  // Typing a search keeps the last rows on screen instead of flashing a skeleton.
  const listed = useQuery({ ...itemsQuery(search), placeholderData: keepPreviousData });
  const unmapped = useQuery(unmappedQuery);
  const selectedItem = useQuery({ ...itemQuery(selected ?? ""), enabled: selected !== undefined });
  const rows = listed.data?.items ?? [];
  const histories = useQueries({ queries: rows.map((item) => priceHistoryQuery(item.id)) });
  const trends = new Map(rows.map((item, index) => [item.id, histories[index]?.data]));

  if (selected !== undefined && selectedItem.isError && isNotFoundError(selectedItem.error)) {
    return <NotFoundState noun="item" backHref="/items" backLabel="Back to items" />;
  }

  const shown = filter === undefined ? rows : rows.filter(FILTERS[filter].keep);
  const total = all.data?.total;
  const waiting = (unmapped.data ?? []).filter((line) => line.review_item_id !== null).length;
  const firstDay = total === 0 && search === "";

  function list(): ReactElement {
    // A first load that failed says so above; the list stays empty rather than "loading".
    if (listed.data === undefined) return listed.isError ? <></> : <ListSkeleton />;
    if (rows.length === 0)
      return (
        <div className="px-4 pb-4">
          <EmptyState
            title={`No item is named like "${search}".`}
            reason={total === undefined ? undefined : `${count(total, "item is", "items are")} hidden by this search.`}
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
        </div>
      );
    if (shown.length === 0 && filter !== undefined)
      return (
        <div className="px-4 pb-4">
          <EmptyState
            title={FILTERS[filter].empty}
            actions={
              <button
                type="button"
                className={buttonClass("secondary", "sm")}
                onClick={() => {
                  setFilter(undefined);
                }}
              >
                Show all items
              </button>
            }
          />
        </div>
      );
    return (
      <ul aria-label="Items">
        {shown.map((item) => {
          const history = trends.get(item.id);
          const values = history?.monthly.slice(-8).map((month) => month.median) ?? [];
          return (
            <li key={item.id}>
              <Link
                to="/items/$id"
                params={{ id: item.id }}
                activeOptions={{ exact: true }}
                className={`${COLUMNS} border-b border-[#161616] px-4 py-2.5 text-xs hover:bg-sur ${
                  item.id === selected ? "bg-[#111] shadow-[inset_2px_0_0_#fff]" : ""
                }`}
              >
                <span className="min-w-0">
                  <span className="block font-medium text-fg">{item.name}</span>
                  <span className="mt-0.5 flex flex-wrap items-center gap-x-1.5 text-[11px] text-dim">
                    <PackLine item={item} />
                  </span>
                </span>
                <span className="text-right font-mono">
                  {item.baseline == null ? (
                    <span className="text-dim" title={baselineText(item.baseline_reason ?? null)}>
                      none
                    </span>
                  ) : (
                    formatPrice(item.baseline.price)
                  )}
                </span>
                <span>
                  {values.length > 0 ? (
                    <Sparkline values={values} />
                  ) : history === undefined ? null : (
                    <span className="text-dim">no prices</span>
                  )}
                </span>
                <span className="text-right font-mono text-mut">{item.supplier_count}</span>
              </Link>
            </li>
          );
        })}
      </ul>
    );
  }

  return (
    <section aria-labelledby="items-heading" className="max-w-[1500px]">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 id="items-heading" className="text-lg font-semibold">
            Items
          </h1>
          <p className="mt-0.5 text-xs text-mut">
            Your item list. A supplier line is compared only once it is matched to an item and its pack size is
            confirmed.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {/* On the first day the empty state carries this as its primary action. */}
          {firstDay ? null : (
            <Link className={buttonClass("secondary")} to="/documents/upload">
              Import item list
            </Link>
          )}
          <input
            aria-label="Search items"
            placeholder="Search items"
            className="w-[220px] max-w-full rounded-md border border-line bg-bg px-2.5 py-1.5 text-xs text-fg placeholder:text-dim focus:border-fg focus:outline-none"
            type="search"
            value={search}
            onChange={(event) => {
              setSearch(event.target.value);
            }}
          />
        </div>
      </div>

      {waiting > 0 ? (
        <div className="mt-3.5 flex flex-wrap items-center justify-between gap-2.5 border-l-2 border-need bg-[#0d0b05] px-2.5 py-1.5 text-xs text-mut">
          <span>
            <StatusDot tone="need" className="mr-1.5">
              {waiting === 1 ? "1 supplier line is not matched to an item" : `${String(waiting)} supplier lines are not matched to an item`}
            </StatusDot>
            {waiting === 1 ? "Nothing from it is compared until it is." : "Nothing from them is compared until they are."}
          </span>
          <Link className={buttonClass("need", "sm")} to="/review" search={{ review_kind: "item_match" }}>
            Match in Check
          </Link>
        </div>
      ) : null}
      {unmapped.isError && unmapped.data === undefined ? (
        <ErrorState
          message={`Couldn't count the supplier lines waiting for a match: ${failureReason(unmapped.error)}.`}
          onRetry={() => void unmapped.refetch()}
        />
      ) : null}

      {listed.isError ? (
        <ErrorState
          message={
            listed.data === undefined
              ? `Couldn't load items: ${failureReason(listed.error)}.`
              : refreshFailed("items", listed.error, listed.dataUpdatedAt, timezone)
          }
          onRetry={() => void listed.refetch()}
        />
      ) : null}

      {firstDay ? (
        <EmptyState
          title="No items yet."
          reason="Import your item list as a spreadsheet, or match supplier lines in Check as quotes and invoices arrive."
          actions={
            <>
              <Link className={buttonClass("primary", "sm")} to="/documents/upload">
                Import item list
              </Link>
              <Link className={buttonClass("secondary", "sm")} to="/documents">
                Add documents
              </Link>
            </>
          }
        />
      ) : (
        <ListDetail
          listWidth="420px"
          placeholder="Pick an item to see its baseline, packs and prices."
          backLabel="Items"
          onBack={() => void navigate({ to: "/items" })}
          detail={selected === undefined ? null : <ItemDetail key={selected} id={selected} />}
          list={
            <>
              <div className="border-b border-line px-3 py-2.5">
                <FilterTabs
                  tabs={[
                    { id: undefined, label: "All", count: listed.data === undefined ? undefined : rows.length },
                    ...(Object.keys(FILTERS) as Filter[]).map((id) => ({
                      id,
                      label: FILTERS[id].label,
                      count: listed.data === undefined ? undefined : rows.filter(FILTERS[id].keep).length,
                      tone: id === "packs" ? ("need" as const) : undefined,
                    })),
                  ]}
                  active={filter}
                  onChange={setFilter}
                />
              </div>
              <div aria-hidden="true" className={`${COLUMNS} border-b border-line px-4 py-1.5 text-[10.5px] text-dim`}>
                <span>Item</span>
                <span className="text-right">Baseline</span>
                <span>Trend</span>
                <span className="text-right">Sup.</span>
              </div>
              {list()}
            </>
          }
        />
      )}
    </section>
  );
}
