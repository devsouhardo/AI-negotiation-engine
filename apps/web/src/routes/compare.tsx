import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { createFileRoute } from "@tanstack/react-router";
import { useEffect, useState, type ReactElement } from "react";

import { isApiError, isNotFoundError } from "@/api/client";
import type { components } from "@/api/types";
import { CompareTable } from "@/components/compare/CompareTable";
import { InputsTable } from "@/components/compare/InputsTable";
import { NotFoundState } from "@/components/NotFoundState";
import { TrapNote } from "@/components/compare/TrapNote";
import { apiClient } from "@/lib/apiClient";
import { formatPrice, formatNumber } from "@/lib/format";

type Comparison = components["schemas"]["Comparison"];
type CanonicalItem = components["schemas"]["CanonicalItemOut"];

type CompareSearch = {
  rfqId?: string;
  itemId?: string;
};

type CompareScope = {
  title: string;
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

async function loadScope(
  rfqId: string | undefined,
  itemId: string | undefined,
): Promise<CompareScope> {
  if (rfqId !== undefined) {
    const { data: rfq } = await apiClient.GET("/rfqs/{rfq_id}", {
      params: { path: { rfq_id: rfqId } },
    });
    if (rfq === undefined) throw new Error("The API returned no RFQ");
    const line = [...rfq.lines].sort(
      (left, right) => left.line_no - right.line_no,
    )[0];
    if (line === undefined) throw new Error("The RFQ has no lines to compare");
    const { data: item } = await apiClient.GET("/items/{item_id}", {
      params: { path: { item_id: line.canonical_item_id } },
    });
    if (item === undefined)
      throw new Error("The API returned no canonical item");
    return { title: rfq.title, item };
  }

  if (itemId !== undefined) {
    const { data: item } = await apiClient.GET("/items/{item_id}", {
      params: { path: { item_id: itemId } },
    });
    if (item === undefined)
      throw new Error("The API returned no canonical item");
    return { title: item.name, item };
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

type PickerOption = { href: string; label: string };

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
  const quoted = new Set(
    quotes.data.items
      .filter((quote) => quote.status !== "superseded")
      .flatMap((quote) => quote.lines.map((line) => line.canonical_item_id)),
  );
  return {
    rfqs: rfqs.data.items
      .filter((rfq) => rfq.status !== "closed")
      .map((rfq) => ({ href: `/compare?rfqId=${rfq.id}`, label: rfq.title })),
    items: items.data.items
      .filter((item) => quoted.has(item.id))
      .map((item) => ({
        href: `/compare?itemId=${item.id}`,
        label: item.name,
      })),
  };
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
    <div>
      <h2 className="text-xs font-semibold uppercase tracking-wide">
        {heading}
      </h2>
      {options.length === 0 ? (
        <p className="mt-2 text-xs text-mut">{empty}</p>
      ) : (
        <ul className="mt-2 space-y-1 text-xs">
          {options.map((option) => (
            <li key={option.href}>
              <a href={option.href} className="underline">
                {option.label}
              </a>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function ComparePicker(): ReactElement {
  const pickerQuery = useQuery({
    queryKey: ["comparison-picker"],
    queryFn: loadPicker,
  });
  return (
    <section aria-labelledby="compare-heading" className="max-w-6xl">
      <h1 id="compare-heading" className="text-lg font-semibold">
        Quote comparison
      </h1>
      <p className="mt-1 text-xs text-mut">
        Choose an RFQ or an item to compare its quotes.
      </p>
      {pickerQuery.isPending ? (
        <p className="mt-4 text-xs text-mut">Loading RFQs and items</p>
      ) : pickerQuery.isError ? (
        <p role="alert" className="mt-4 text-xs text-bad">
          {errorTitle(pickerQuery.error)}
        </p>
      ) : (
        <div className="mt-4 grid gap-6 sm:grid-cols-2">
          <PickerList
            heading="Open RFQs"
            options={pickerQuery.data.rfqs}
            empty="No open RFQs."
          />
          <PickerList
            heading="Items with quotes"
            options={pickerQuery.data.items}
            empty="No items with quotes."
          />
        </div>
      )}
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
  if (scopeQuery.isPending || comparisonQuery.isPending) {
    return <p className="text-xs text-mut">Loading comparison</p>;
  }
  if (scopeQuery.isError || comparisonQuery.isError) {
    const error = scopeQuery.error ?? comparisonQuery.error;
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
      <p role="alert" className="text-xs text-bad">
        {errorTitle(error)}
      </p>
    );
  }

  const comparison = comparisonQuery.data;
  const title = scopeQuery.data.title;
  const baseUnit = scopeQuery.data.item.base_unit;
  const baseline = comparison.baseline;
  const baselineSummary =
    baseline === null
      ? "No deterministic baseline is available yet."
      : `Baseline ${formatPrice(baseline.price)} /${baseUnit} (${baseline.source_reference}, ${baseline.supplier.name}).`;

  return (
    <section aria-labelledby="compare-heading" className="max-w-[1500px]">
      <div>
        <h1 id="compare-heading" className="text-lg font-semibold">
          Quote comparison{title === "" ? "" : ` · ${title}`}
        </h1>
        <p className="mt-1 text-xs text-mut">
          {baselineSummary} {comparison.rows.length} quotes received. Toggle to
          see why raw numbers cannot be compared.
        </p>
      </div>

      <div className="mt-4 flex flex-wrap gap-4 text-xs">
        <label className="flex items-center gap-2">
          <input
            type="checkbox"
            checked={normalized}
            aria-label={`Normalized view (per ${baseUnit}, ex tax, landed, ${comparison.currency})`}
            onChange={(event) => {
              setNormalized(event.target.checked);
            }}
          />
          Normalized view (per {baseUnit}, ex tax, landed, {comparison.currency}
          )
        </label>
        {packs.map((pack) => {
          if (pack.units_per_pack === null) {
            return (
              <span key={pack.id}>
                ItemPack: 1 {pack.pack_name} = units not stated
              </span>
            );
          }
          const label = `ItemPack: 1 ${pack.pack_name} = ${formatNumber(pack.units_per_pack)} ${baseUnit} (confirm)`;
          const ticked = pack.confirmed || confirmingPackId === pack.id;
          return (
            <label key={pack.id} className="flex items-center gap-2">
              <input
                type="checkbox"
                checked={ticked}
                disabled={ticked || confirmMutation.isPending}
                aria-label={label}
                onChange={(event) => {
                  if (event.target.checked) {
                    setConfirmingPackId(pack.id);
                    confirmMutation.mutate(pack.id);
                  }
                }}
              />
              {label}
            </label>
          );
        })}
      </div>
      {confirmMutation.isError ? (
        <p role="alert" className="mt-3 text-xs text-bad">
          {errorTitle(confirmMutation.error)}
        </p>
      ) : null}

      <div className="mt-4">
        <CompareTable
          comparison={comparison}
          normalized={normalized}
          baseUnit={baseUnit}
        />
      </div>
      <div className="mt-4">
        <TrapNote
          comparison={comparison}
          normalized={normalized}
          baseUnit={baseUnit}
        />
      </div>
      <section aria-labelledby="inputs-heading" className="mt-7">
        <h2
          id="inputs-heading"
          className="text-xs font-semibold uppercase tracking-wide"
        >
          Normalization inputs per line
        </h2>
        <div className="mt-2">
          <InputsTable inputs={comparison.inputs} />
        </div>
      </section>
    </section>
  );
}
