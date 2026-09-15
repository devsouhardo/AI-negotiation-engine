import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { createFileRoute } from "@tanstack/react-router";
import { useEffect, useState, type ReactElement } from "react";

import { isApiError } from "@/api/client";
import type { components } from "@/api/types";
import { CompareTable } from "@/components/compare/CompareTable";
import { InputsTable } from "@/components/compare/InputsTable";
import { TrapNote } from "@/components/compare/TrapNote";
import { apiClient } from "@/lib/apiClient";
import { formatPrice } from "@/lib/format";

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
  const pack = (scopeQuery.data?.item.packs ?? []).find(
    (candidate) => candidate.pack_name.toLowerCase() === "case",
  );
  const [packConfirmation, setPackConfirmation] = useState<{
    packId: string;
    confirmed: boolean;
  } | null>(null);
  const packConfirmed =
    pack?.confirmed === true ||
    (pack !== undefined &&
      packConfirmation?.packId === pack.id &&
      packConfirmation.confirmed);
  const confirmMutation = useMutation({
    mutationFn: async (): Promise<void> => {
      if (pack === undefined) throw new Error("The case pack is not available");
      const { data } = await apiClient.POST("/packs/{pack_id}/confirm", {
        params: { path: { pack_id: pack.id } },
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
      setPackConfirmation(null);
    },
  });

  useEffect(() => {
    document.title = "Quote comparison · APRON";
  }, []);

  if (scopeId === undefined) {
    return (
      <section aria-labelledby="compare-heading" className="max-w-6xl">
        <h1 id="compare-heading" className="text-lg font-semibold">
          Quote comparison
        </h1>
        <p className="mt-2 text-xs text-bad">
          Open this screen with an rfqId or itemId search parameter.
        </p>
      </section>
    );
  }
  if (scopeQuery.isPending || comparisonQuery.isPending) {
    return <p className="text-xs text-mut">Loading comparison</p>;
  }
  if (scopeQuery.isError || comparisonQuery.isError) {
    const error = scopeQuery.error ?? comparisonQuery.error;
    return (
      <p role="alert" className="text-xs text-bad">
        {errorTitle(error)}
      </p>
    );
  }

  const comparison = comparisonQuery.data;
  const title = scopeQuery.data.title;
  const baseline = comparison.baseline;
  const baselineSummary =
    baseline === null
      ? "No deterministic baseline is available yet."
      : `Baseline ${formatPrice(baseline.price)} /each (${baseline.source_reference}, ${baseline.supplier.name}).`;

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
            aria-label={`Normalized view (per each, ex tax, landed, ${comparison.currency})`}
            onChange={(event) => {
              setNormalized(event.target.checked);
            }}
          />
          Normalized view (per each, ex tax, landed, {comparison.currency})
        </label>
        <label className="flex items-center gap-2">
          <input
            type="checkbox"
            checked={pack?.confirmed === true || packConfirmed}
            disabled={
              pack === undefined ||
              pack.confirmed ||
              packConfirmed ||
              confirmMutation.isPending
            }
            aria-label="ItemPack: 1 case = 10 boxes = 1,000 each (confirm)"
            onChange={(event) => {
              if (event.target.checked && !pack?.confirmed) {
                setPackConfirmation(
                  pack === undefined
                    ? null
                    : { packId: pack.id, confirmed: true },
                );
                confirmMutation.mutate();
              }
            }}
          />
          ItemPack: 1 case = 10 boxes = 1,000 each (confirm)
        </label>
      </div>
      {confirmMutation.isError ? (
        <p role="alert" className="mt-3 text-xs text-bad">
          {errorTitle(confirmMutation.error)}
        </p>
      ) : null}

      <div className="mt-4">
        <CompareTable comparison={comparison} normalized={normalized} />
      </div>
      <div className="mt-4">
        <TrapNote comparison={comparison} normalized={normalized} />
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
