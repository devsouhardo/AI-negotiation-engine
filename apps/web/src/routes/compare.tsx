import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { createFileRoute, Link } from "@tanstack/react-router";
import { useEffect, useState, type ReactElement } from "react";

import { isApiError, isNotFoundError } from "@/api/client";
import type { components } from "@/api/types";
import { CompareHero } from "@/components/compare/CompareHero";
import { CompareTable } from "@/components/compare/CompareTable";
import { TrapNote } from "@/components/compare/TrapNote";
import {
  baselineSourceWords,
  checkSearch,
  isZero,
} from "@/components/compare/words";
import { NotFoundState } from "@/components/NotFoundState";
import { buttonClass } from "@/components/ui/button";
import {
  EmptyState,
  ErrorState,
  Skeleton,
  SkeletonRows,
} from "@/components/ui/states";
import { apiClient } from "@/lib/apiClient";
import { formatNumber, formatPrice } from "@/lib/format";
import { openReviewQuery } from "@/lib/journeyQueries";

type Comparison = components["schemas"]["Comparison"];
type CanonicalItem = components["schemas"]["CanonicalItemOut"];

type CompareSearch = {
  rfqId?: string;
  itemId?: string;
};

type CompareScope = {
  rfqTitle: string | null;
  item: CanonicalItem;
};

export const Route = createFileRoute("/compare")({
  validateSearch: (search): CompareSearch => {
    const next: CompareSearch = {};
    if (typeof search.rfqId === "string") next.rfqId = search.rfqId;
    if (typeof search.itemId === "string") next.itemId = search.itemId;
    return next;
  },
  component: ComparePage,
});

function errorTitle(error: unknown): string {
  if (isApiError(error)) return error.title;
  if (error instanceof Error && error.message.trim() !== "")
    return error.message;
  return "The comparison could not be loaded";
}

async function loadItem(itemId: string): Promise<CanonicalItem> {
  const { data: item } = await apiClient.GET("/items/{item_id}", {
    params: { path: { item_id: itemId } },
  });
  if (item === undefined) throw new Error("The API returned no canonical item");
  return item;
}

async function loadScope(
  rfqId: string | undefined,
  itemId: string | undefined,
): Promise<CompareScope> {
  if (rfqId !== undefined) {
    const { data: rfq } = await apiClient.GET("/rfqs/{rfq_id}", {
      params: { path: { rfq_id: rfqId } },
    });
    if (rfq === undefined) throw new Error("The API returned no RFQ");
    // The API compares an RFQ's first line; the title follows the same line.
    const line = [...rfq.lines].sort(
      (left, right) => left.line_no - right.line_no,
    )[0];
    if (line === undefined) throw new Error("The RFQ has no lines to compare");
    return {
      rfqTitle: rfq.title,
      item: await loadItem(line.canonical_item_id),
    };
  }
  if (itemId !== undefined) {
    return { rfqTitle: null, item: await loadItem(itemId) };
  }
  throw new Error("Choose an RFQ or canonical item to compare");
}

async function loadComparison(
  rfqId: string | undefined,
  itemId: string | undefined,
): Promise<Comparison> {
  const query =
    rfqId !== undefined
      ? { rfq_id: rfqId }
      : itemId !== undefined
        ? { canonical_item_id: itemId }
        : undefined;
  if (query === undefined)
    throw new Error("Choose an RFQ or canonical item to compare");
  const { data } = await apiClient.GET("/compare", { params: { query } });
  if (data === undefined) throw new Error("The API returned no comparison");
  return data;
}

type PickerOption = {
  key: string;
  search: CompareSearch;
  label: string;
  quotes: number;
  detail: string | null;
};

const RFQ_STATUS: Record<components["schemas"]["RfqStatus"], string> = {
  draft: "draft",
  sent: "sent",
  closed: "closed",
};

async function loadPicker(): Promise<{
  rfqs: PickerOption[];
  items: PickerOption[];
}> {
  // ponytail: first 200 of each list; page or add a server-side filter if a tenant outgrows that.
  const query = { limit: 200 };
  const [rfqs, quotes, items] = await Promise.all([
    apiClient.GET("/rfqs", { params: { query } }),
    apiClient.GET("/quotes", { params: { query } }),
    apiClient.GET("/items", { params: { query } }),
  ]);
  if (
    rfqs.data === undefined ||
    quotes.data === undefined ||
    items.data === undefined
  )
    throw new Error("The API returned no RFQs, quotes or items");
  const live = quotes.data.items.filter(
    (quote) => quote.status !== "superseded",
  );
  const quotesFor = (itemId: string): number =>
    live.filter((quote) =>
      quote.lines.some((line) => line.canonical_item_id === itemId),
    ).length;
  return {
    rfqs: rfqs.data.items
      .filter((rfq) => rfq.status !== "closed")
      .map((rfq) => ({
        key: rfq.id,
        search: { rfqId: rfq.id },
        label: rfq.title,
        quotes: live.filter((quote) => quote.rfq_id === rfq.id).length,
        detail: RFQ_STATUS[rfq.status],
      })),
    items: items.data.items
      .map((item) => ({
        key: item.id,
        search: { itemId: item.id },
        label: item.name,
        quotes: quotesFor(item.id),
        detail: null,
      }))
      .filter((item) => item.quotes > 0),
  };
}

function quoteCount(count: number): string {
  if (count === 0) return "no quotes yet";
  return count === 1 ? "1 quote" : `${count.toString()} quotes`;
}

function Breadcrumb(): ReactElement {
  return (
    <nav aria-label="Breadcrumb" className="text-[11px] text-dim">
      <Link className="hover:text-fg" to="/opportunities">
        Find
      </Link>
      {" · "}
      <Link className="hover:text-fg" to="/compare">
        Quote comparison
      </Link>
    </nav>
  );
}

function PickerList({
  heading,
  options,
  empty,
}: {
  heading: string;
  options: PickerOption[];
  empty: string;
}): ReactElement {
  return (
    <section aria-label={heading}>
      <h2 className="text-[11px] font-medium text-dim">{heading}</h2>
      {options.length === 0 ? (
        <p className="mt-2 text-xs text-mut">{empty}</p>
      ) : (
        <ul className="mt-1 text-xs">
          {options.map((option) => (
            <li
              key={option.key}
              className="flex animate-rise items-baseline justify-between gap-4 border-b border-line/60 py-2.5"
            >
              <Link to="/compare" search={option.search} className="font-medium hover:underline">
                {option.label}
              </Link>
              <span className="shrink-0 text-mut">
                {quoteCount(option.quotes)}
                {option.detail === null ? "" : ` · ${option.detail}`}
              </span>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function ComparePicker(): ReactElement {
  const pickerQuery = useQuery({
    queryKey: ["comparison-picker"],
    queryFn: loadPicker,
  });
  const data = pickerQuery.data;
  return (
    <section aria-labelledby="compare-heading" className="max-w-3xl">
      <Breadcrumb />
      <h1 id="compare-heading" className="mt-1 text-lg font-semibold">
        Quote comparison
      </h1>
      <p className="mt-0.5 text-xs text-mut">
        Pick an RFQ or an item to see its quotes side by side.
      </p>
      {pickerQuery.isError ? (
        <ErrorState
          message={errorTitle(pickerQuery.error)}
          stale={data !== undefined}
          onRetry={() => void pickerQuery.refetch()}
        />
      ) : null}
      {data === undefined ? (
        pickerQuery.isError ? null : (
          <SkeletonRows rows={4} columns={2} label="Loading RFQs and items" />
        )
      ) : data.rfqs.length === 0 && data.items.length === 0 ? (
        <EmptyState
          title="Nothing to compare yet"
          reason="A comparison needs supplier quotes. Bring in a quote, or send an RFQ and APRON reads the replies."
          actions={
            <Link className={buttonClass("primary")} to="/documents/upload">
              Bring in quotes
            </Link>
          }
        />
      ) : (
        <div className="mt-5 grid gap-6">
          <PickerList
            heading="Open RFQs"
            options={data.rfqs}
            empty="No open RFQs."
          />
          <PickerList
            heading="Items with quotes"
            options={data.items}
            empty="No items with quotes yet."
          />
        </div>
      )}
    </section>
  );
}

function CompareSkeleton(): ReactElement {
  return (
    <section aria-label="Quote comparison" className="max-w-[1200px]">
      <Skeleton className="h-2 w-32" />
      <Skeleton className="mt-3 h-4 w-64" />
      <Skeleton className="mt-2 h-2.5 w-96 max-w-full" />
      <div className="mt-4 h-[74px] rounded-[10px] border border-line" />
      <SkeletonRows rows={4} columns={4} label="Loading comparison" />
    </section>
  );
}

export function ComparePage(): ReactElement {
  const { rfqId, itemId } = Route.useSearch();
  const [normalized, setNormalized] = useState(true);
  const queryClient = useQueryClient();
  const scopeId = rfqId ?? itemId;
  const scopeQuery = useQuery({
    queryKey: ["comparison-scope", scopeId],
    enabled: scopeId !== undefined,
    queryFn: () => loadScope(rfqId, itemId),
  });
  const comparisonQuery = useQuery({
    queryKey: ["comparison", rfqId ?? null, itemId ?? null],
    enabled: scopeId !== undefined,
    queryFn: () => loadComparison(rfqId, itemId),
  });
  // Shared with the journey sidebar: finds the Check question that unblocks a quote.
  const reviewQuery = useQuery({
    ...openReviewQuery,
    enabled: scopeId !== undefined,
  });
  const packs = scopeQuery.data?.item.packs ?? [];
  // Ticked synchronously on click: useMutation's variables reach the render only after
  // TanStack Query's batched notify, so a controlled checkbox reading them snaps back
  // unchecked for a frame and the click looks like it did nothing.
  const [confirmingPackId, setConfirmingPackId] = useState<string | null>(null);
  const confirmMutation = useMutation({
    mutationFn: async (packId: string): Promise<void> => {
      const { data } = await apiClient.POST("/packs/{pack_id}/confirm", {
        params: { path: { pack_id: packId } },
      });
      if (data === undefined)
        throw new Error("The API returned no confirmed pack");
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["comparison"] });
      void queryClient.invalidateQueries({
        queryKey: ["comparison-scope", scopeId],
      });
    },
    onError: () => {
      setConfirmingPackId(null);
    },
  });

  useEffect(() => {
    document.title = "Quote comparison · APRON";
  }, []);

  if (scopeId === undefined) return <ComparePicker />;

  const scope = scopeQuery.data;
  const comparison = comparisonQuery.data;
  const error = scopeQuery.error ?? comparisonQuery.error;
  const retry = (): void => {
    void scopeQuery.refetch();
    void comparisonQuery.refetch();
  };
  // Wait for both before choosing an error: the scope's 404 outranks the comparison's 422.
  if (scopeQuery.isPending || comparisonQuery.isPending) {
    return <CompareSkeleton />;
  }
  if (scope === undefined || comparison === undefined) {
    if (isNotFoundError(error)) {
      return (
        <NotFoundState
          noun="comparison"
          backHref="/opportunities"
          backLabel="Back to opportunities"
        />
      );
    }
    return (
      <section aria-label="Quote comparison" className="max-w-[1200px]">
        <Breadcrumb />
        <ErrorState message={errorTitle(error)} onRetry={retry} />
      </section>
    );
  }

  const item = scope.item;
  const baseUnit = item.base_unit;
  const baseline = comparison.baseline;
  const facts = [
    scope.rfqTitle,
    quoteCount(comparison.rows.length),
    isZero(comparison.annual_volume)
      ? "no invoiced volume in the last year"
      : `you buy ${formatNumber(comparison.annual_volume)} ${baseUnit} a year`,
    baseline === null
      ? "no baseline yet"
      : `Baseline ${formatPrice(baseline.price)} /${baseUnit} from ${baselineSourceWords(baseline)}`,
  ].filter((fact) => fact !== null);
  const reviews = reviewQuery.data ?? [];

  return (
    <section aria-labelledby="compare-heading" className="max-w-[1200px]">
      <Breadcrumb />
      <div className="mt-1 flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h1 id="compare-heading" className="text-lg font-semibold">
            {item.name}
          </h1>
          <p className="mt-0.5 text-xs text-mut">
            {facts.map((fact, index) => (
              <span key={fact}>
                {index > 0 ? " · " : null}
                <span>{fact}</span>
              </span>
            ))}
          </p>
        </div>
        <label
          className={`${buttonClass("secondary", "sm")} cursor-pointer gap-2 max-sm:whitespace-normal`}
        >
          <input
            type="checkbox"
            className="accent-fg"
            checked={normalized}
            aria-label={`Normalized view (per ${baseUnit}, ex tax, landed, ${comparison.currency})`}
            onChange={(event) => {
              setNormalized(event.target.checked);
            }}
          />
          Normalized view (per {baseUnit}, ex tax, landed, {comparison.currency}
          )
        </label>
      </div>

      {error === null ? null : (
        <ErrorState message={errorTitle(error)} onRetry={retry} stale />
      )}

      {comparison.rows.length === 0 ? null : normalized ? (
        <CompareHero
          comparison={comparison}
          baseUnit={baseUnit}
          itemId={item.id}
        />
      ) : (
        <TrapNote comparison={comparison} />
      )}

      {comparison.rows.length === 0 ? (
        <EmptyState
          title="No quotes for this item yet"
          reason="Quotes appear here once APRON has read them. Bring in a supplier quote to compare it with what you pay now."
          actions={
            <Link className={buttonClass("primary")} to="/documents/upload">
              Bring in a quote
            </Link>
          }
        />
      ) : (
        <CompareTable
          comparison={comparison}
          normalized={normalized}
          baseUnit={baseUnit}
          checkSearch={(kind) => checkSearch(reviews, kind, item.id)}
        />
      )}

      {packs.length === 0 ? null : (
        <section aria-label="Pack sizes" className="mt-6 text-xs">
          <h2 className="text-[11px] font-medium text-dim">
            Pack sizes for {item.name}: tick one to confirm it
          </h2>
          <ul className="mt-2 flex flex-wrap gap-x-6 gap-y-2">
            {packs.map((pack) => {
              if (pack.units_per_pack === null) {
                return (
                  <li key={pack.id} className="text-mut">
                    1 {pack.pack_name} = size not stated
                  </li>
                );
              }
              const size = `1 ${pack.pack_name} = ${formatNumber(pack.units_per_pack)} ${baseUnit}`;
              const ticked = pack.confirmed || confirmingPackId === pack.id;
              return (
                <li key={pack.id}>
                  <label className="flex cursor-pointer items-center gap-2">
                    <input
                      type="checkbox"
                      className="accent-ok"
                      checked={ticked}
                      disabled={ticked || confirmMutation.isPending}
                      // The e2e suites find packs by this name; the visible text is its plain part.
                      aria-label={`ItemPack: ${size} (confirm)`}
                      onChange={(event) => {
                        if (event.target.checked) {
                          setConfirmingPackId(pack.id);
                          confirmMutation.mutate(pack.id);
                        }
                      }}
                    />
                    {size}
                    {pack.confirmed ? (
                      <span className="text-ok">confirmed</span>
                    ) : null}
                  </label>
                </li>
              );
            })}
          </ul>
          {confirmMutation.isError ? (
            <ErrorState message={errorTitle(confirmMutation.error)} />
          ) : null}
        </section>
      )}
    </section>
  );
}
