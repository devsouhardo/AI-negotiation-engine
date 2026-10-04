import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { ReactElement } from "react";
import { useMemo, useState } from "react";

import { isApiError } from "@/api/client";
import type { components } from "@/api/types";
import { apiClient } from "@/lib/apiClient";
import {
  REVIEW_KINDS,
  REVIEW_KIND_LABELS,
  type ReviewKind,
} from "@/lib/reviewKinds";

import { ResolveAction, type ResolvePayload } from "./ResolveAction";

type ReviewItem = components["schemas"]["ReviewItemOut"];
type ReviewStatus = components["schemas"]["ReviewStatus"];
type Resolution = { item: ReviewItem; payload: ResolvePayload };
type MutationContext = { previous: ReviewItem[] | undefined };

const REVIEW_QUERY_ROOT = ["review"] as const;

function errorTitle(error: unknown): string {
  if (isApiError(error)) return error.title;
  if (error instanceof Error && error.message.trim() !== "")
    return error.message;
  return "The review action could not be completed";
}

function sourceHref(item: ReviewItem): string {
  switch (item.subject_type) {
    case "document":
      return `/documents/${item.subject_id}`;
    case "item":
    case "canonical_item":
    case "item_pack":
      return `/items/${item.subject_id}`;
    case "opportunity":
      return `/opportunities?id=${item.subject_id}`;
    case "negotiation":
      return `/negotiations/${item.subject_id}`;
    case "contract":
      return `/contracts/${item.subject_id}`;
    default:
      return `/${item.subject_type}/${item.subject_id}`;
  }
}

function kindClass(kind: ReviewKind): string {
  return kind === "fabricated_number" || kind === "sender_mismatch"
    ? "text-bad"
    : "text-warn";
}

export function ReviewTable(): ReactElement {
  const [kindFilter, setKindFilter] = useState<ReviewKind | "">("");
  const [statusFilter, setStatusFilter] = useState<ReviewStatus | "">("open");
  const [showResolved, setShowResolved] = useState(false);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const queryClient = useQueryClient();

  const queryFilters = useMemo(() => {
    const query: { status?: ReviewStatus; kind?: ReviewKind } = {};
    if (!(showResolved && statusFilter === "open")) {
      const status = statusFilter || "open";
      query.status = status;
    }
    if (kindFilter !== "") query.kind = kindFilter;
    return query;
  }, [kindFilter, showResolved, statusFilter]);

  const queryKey = useMemo(
    () =>
      [
        ...REVIEW_QUERY_ROOT,
        queryFilters.status ?? "all",
        queryFilters.kind ?? "all",
      ] as const,
    [queryFilters.kind, queryFilters.status],
  );

  const reviewQuery = useQuery({
    queryKey,
    queryFn: async (): Promise<ReviewItem[]> => {
      const { data } = await apiClient.GET("/review", {
        params: { query: queryFilters },
      });
      return data ?? [];
    },
  });

  const resolveMutation = useMutation<
    ReviewItem,
    unknown,
    Resolution,
    MutationContext
  >({
    mutationFn: async ({ item, payload }): Promise<ReviewItem> => {
      const { data } = await apiClient.POST("/review/{item_id}/resolve", {
        params: { path: { item_id: item.id } },
        body: payload,
      });
      if (data === undefined)
        throw new Error("The API returned no review item");
      return data;
    },
    onMutate: async ({ item }) => {
      await queryClient.cancelQueries({ queryKey });
      const previous = queryClient.getQueryData<ReviewItem[]>(queryKey);
      queryClient.setQueryData<ReviewItem[]>(queryKey, (current) =>
        current?.filter((candidate) => candidate.id !== item.id),
      );
      return { previous };
    },
    onError: (error, { item }, context) => {
      if (context) queryClient.setQueryData(queryKey, context.previous);
      setErrors((current) => ({ ...current, [item.id]: errorTitle(error) }));
    },
    onSuccess: (_data, { item }) => {
      setErrors((current) => {
        return Object.fromEntries(
          Object.entries(current).filter(([id]) => id !== item.id),
        );
      });
    },
    onSettled: () => {
      void queryClient.invalidateQueries({ queryKey: REVIEW_QUERY_ROOT });
    },
  });

  const grouped = useMemo(() => {
    const groups = new Map<ReviewKind, ReviewItem[]>();
    for (const item of reviewQuery.data ?? []) {
      const group = groups.get(item.kind) ?? [];
      group.push(item);
      groups.set(item.kind, group);
    }
    return [...groups.entries()];
  }, [reviewQuery.data]);

  function updateStatus(value: string): void {
    const next = value as ReviewStatus | "";
    setStatusFilter(next);
    if (next === "") setShowResolved(true);
    if (next === "open") setShowResolved(false);
  }

  return (
    <section aria-labelledby="review-heading" className="max-w-6xl">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 id="review-heading" className="text-lg font-semibold">
            Review queue
          </h1>
          <p className="mt-1 text-xs text-mut">
            Items the system refused to guess about. Resolve only with a typed
            decision.
          </p>
        </div>
        <div className="flex flex-wrap items-end gap-3 text-xs">
          <label className="grid gap-1 text-[11px] text-mut">
            Kind
            <select
              aria-label="Kind filter"
              className="border border-line bg-bg px-2 py-1 text-xs text-fg"
              value={kindFilter}
              onChange={(event) => {
                setKindFilter(event.target.value as ReviewKind | "");
              }}
            >
              <option value="">All kinds</option>
              {REVIEW_KINDS.map((kind) => (
                <option key={kind} value={kind}>
                  {REVIEW_KIND_LABELS[kind]}
                </option>
              ))}
            </select>
          </label>
          <label className="grid gap-1 text-[11px] text-mut">
            Status
            <select
              aria-label="Status filter"
              className="border border-line bg-bg px-2 py-1 text-xs text-fg"
              value={statusFilter}
              onChange={(event) => {
                updateStatus(event.target.value);
              }}
            >
              <option value="open">Open</option>
              <option value="resolved">Resolved</option>
              <option value="dismissed">Dismissed</option>
              <option value="">All statuses</option>
            </select>
          </label>
          <label className="flex items-center gap-2 pb-1 text-xs text-fg">
            <input
              type="checkbox"
              checked={showResolved}
              onChange={(event) => {
                setShowResolved(event.target.checked);
                if (!event.target.checked && statusFilter === "") {
                  setStatusFilter("open");
                }
              }}
            />
            Show resolved items
          </label>
        </div>
      </div>

      {reviewQuery.isPending ? (
        <p className="mt-6 text-xs text-mut">Loading review items</p>
      ) : null}
      {reviewQuery.isError ? (
        <p role="alert" className="mt-6 text-xs text-bad">
          {errorTitle(reviewQuery.error)}
        </p>
      ) : null}
      {!reviewQuery.isPending &&
      !reviewQuery.isError &&
      grouped.length === 0 ? (
        <p className="mt-6 text-xs text-mut">
          No review items match these filters.
        </p>
      ) : null}

      <div className="mt-6 space-y-6">
        {grouped.map(([kind, items]) => (
          <section key={kind} aria-labelledby={`review-kind-${kind}`}>
            <h2
              id={`review-kind-${kind}`}
              className={`mb-2 text-xs font-semibold uppercase tracking-wide ${kindClass(kind)}`}
            >
              {REVIEW_KIND_LABELS[kind]} ({items.length})
            </h2>
            {/* Focusable so a keyboard can scroll the table sideways (axe scrollable-region-focusable). */}
            <div
              className="overflow-x-auto"
              tabIndex={0}
              aria-label={REVIEW_KIND_LABELS[kind]}
            >
              <table className="w-full border-collapse text-xs">
                <thead>
                  <tr className="border-b border-line text-left text-mut">
                    <th className="py-2 pr-4 font-normal">ID</th>
                    <th className="py-2 pr-4 font-normal">What</th>
                    <th className="py-2 pr-4 font-normal">Source</th>
                    <th className="py-2 pr-4 font-normal">Age</th>
                    <th className="py-2 text-right font-normal">Action</th>
                  </tr>
                </thead>
                <tbody>
                  {items.map((item) => {
                    const pending =
                      resolveMutation.isPending &&
                      resolveMutation.variables.item.id === item.id;
                    return (
                      <tr
                        key={item.id}
                        className="border-b border-line/60 align-top"
                      >
                        <td className="whitespace-nowrap py-3 pr-4 font-mono text-[11px] text-mut">
                          {item.id.slice(0, 8)}
                        </td>
                        <td className="max-w-sm py-3 pr-4">
                          <p>{item.subject_summary ?? item.subject_type}</p>
                          <p className="mt-1 text-[11px] text-mut">
                            {item.reason}
                          </p>
                          {errors[item.id] ? (
                            <p role="alert" className="mt-2 text-xs text-bad">
                              {errors[item.id]}
                            </p>
                          ) : null}
                        </td>
                        <td className="whitespace-nowrap py-3 pr-4">
                          <a className="underline" href={sourceHref(item)}>
                            {item.subject_type}
                          </a>
                        </td>
                        <td className="whitespace-nowrap py-3 pr-4 text-mut">
                          {item.age_days}d
                        </td>
                        <td className="py-3 text-right">
                          <ResolveAction
                            item={item}
                            sourceHref={sourceHref(item)}
                            disabled={pending}
                            onResolve={(payload) => {
                              resolveMutation.mutate({ item, payload });
                            }}
                          />
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </section>
        ))}
      </div>
    </section>
  );
}
