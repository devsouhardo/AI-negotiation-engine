import { queryOptions, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import type { ReactElement } from "react";
import { useState } from "react";

import { isApiError } from "@/api/client";
import type { components } from "@/api/types";
import { buttonClass } from "@/components/ui/button";
import { EmptyState, ErrorState, Skeleton } from "@/components/ui/states";
import { apiClient } from "@/lib/apiClient";
import { openReviewQuery } from "@/lib/journeyQueries";
import {
  REVIEW_BLOCKS,
  REVIEW_KIND_LABELS,
  describeReview,
  groupReviews,
  reviewAge,
  type ReviewKind,
} from "@/lib/reviewKinds";

import type { ResolvePayload } from "./ResolveAction";
import { ReviewDetail } from "./ReviewDetail";

type ReviewItem = components["schemas"]["ReviewItemOut"];
type Resolution = { item: ReviewItem; payload: ResolvePayload; search: ReviewSearch };
type MutationContext = { previous: ReviewItem[] | undefined };

/**
 * /review search params. `id` selects a question; the rest narrow the list. Kind, status and
 * supplier are prefixed because every route's search keys share one router-wide type and
 * /documents owns a narrower `kind` and `status` (same reason as /activity's run_ keys).
 */
export type ReviewSearch = {
  id?: string;
  review_kind?: ReviewKind;
  review_status?: "resolved" | "dismissed";
  subject_type?: string;
  /** A supplier's id: only the questions about that supplier, as a supplier record's Answer opens. */
  review_supplier?: string;
};

export type ReviewQueueProps = {
  search: ReviewSearch;
  onSearch: (next: ReviewSearch, options?: { replace?: boolean }) => void;
};

// How long an answered question takes to fade out of the list before it is removed.
const EXIT_MS = 160;

/** The list Check shows. Open questions for every supplier share the journey sidebar's query. */
function listQueryFor(status: "open" | "resolved" | "dismissed", supplierId: string | undefined) {
  if (status === "open" && supplierId === undefined) return openReviewQuery;
  return queryOptions({
    queryKey: ["review", status, "supplier", supplierId ?? "all"],
    queryFn: async (): Promise<ReviewItem[]> => {
      const { data } = await apiClient.GET("/review", { params: { query: { status, supplier_id: supplierId ?? null } } });
      return data ?? [];
    },
  });
}

function errorTitle(error: unknown): string {
  if (isApiError(error)) return error.title;
  if (error instanceof Error && error.message.trim() !== "") return error.message;
  return "The review action could not be completed";
}

function withId(search: ReviewSearch, id: string | undefined): ReviewSearch {
  const next = { ...search };
  delete next.id;
  return id === undefined ? next : { ...next, id };
}

function questions(count: number): string {
  return `${count.toString()} ${count === 1 ? "question" : "questions"}`;
}

/** Placeholder in the shape of the list and one question. */
function QueueSkeleton(): ReactElement {
  return (
    <div
      role="status"
      aria-label="Loading questions"
      className="mt-4 grid overflow-hidden rounded-[10px] border border-line lg:min-h-[470px] lg:grid-cols-[340px_1fr]"
    >
      <div className="lg:border-r lg:border-line">
        <Skeleton className="mx-4 mb-2 mt-4 h-2 w-28" />
        {[0, 1, 2, 3].map((row) => (
          <div key={row} className="space-y-2 border-b border-line/50 px-4 py-3">
            <Skeleton className={`h-2.5 ${row % 2 === 0 ? "w-4/5" : "w-3/5"}`} />
            <Skeleton className="h-2 w-2/5" />
          </div>
        ))}
      </div>
      <div className="hidden space-y-3 px-5 py-4 lg:block">
        <Skeleton className="h-2 w-40" />
        <Skeleton className="h-4 w-3/5" />
        <Skeleton className="h-2.5 w-4/5" />
        <div className="grid grid-cols-2 gap-3 pt-2">
          <Skeleton className="h-20 w-full" />
          <Skeleton className="h-20 w-full" />
        </div>
        <Skeleton className="h-7 w-56" />
      </div>
    </div>
  );
}

/**
 * Check: open review items as plain questions, grouped by what they block, with the
 * selected one's evidence and answers beside the list. Phones show the list, then one question.
 */
export function ReviewQueue({ search, onSearch }: ReviewQueueProps): ReactElement {
  const queryClient = useQueryClient();
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [leaving, setLeaving] = useState<string | null>(null);
  const status = search.review_status ?? "open";
  const listQuery = useQuery(listQueryFor(status, search.review_supplier));

  const all = listQuery.data ?? [];
  const items = all.filter(
    (item) =>
      (search.review_kind === undefined || item.kind === search.review_kind) &&
      (search.subject_type === undefined || item.subject_type === search.subject_type),
  );
  const groups = groupReviews(items);
  const ordered = groups.flatMap((group) => group.items);
  const listed = search.id === undefined ? undefined : all.find((item) => item.id === search.id);

  // A link to a question outside this view (answered, or another status) still opens it.
  const single = useQuery({
    queryKey: ["review", "item", search.id],
    enabled: search.id !== undefined && listQuery.isSuccess && listed === undefined,
    queryFn: async (): Promise<ReviewItem> => {
      if (search.id === undefined) throw new Error("Choose a question");
      const { data } = await apiClient.GET("/review/{item_id}", {
        params: { path: { item_id: search.id } },
      });
      if (data === undefined) throw new Error("The API returned no review item");
      return data;
    },
  });
  const selected = search.id === undefined ? ordered[0] : (listed ?? single.data);

  const resolve = useMutation<ReviewItem, unknown, Resolution, MutationContext>({
    mutationFn: async ({ item, payload }): Promise<ReviewItem> => {
      const { data } = await apiClient.POST("/review/{item_id}/resolve", {
        params: { path: { item_id: item.id } },
        body: payload,
      });
      if (data === undefined) throw new Error("The API returned no review item");
      return data;
    },
    // Only open questions are answered, so the list they leave is the open one being shown.
    onMutate: async ({ item, search: at }) => {
      const { queryKey } = listQueryFor("open", at.review_supplier);
      await queryClient.cancelQueries({ queryKey });
      const previous = queryClient.getQueryData(queryKey);
      queryClient.setQueryData(queryKey, (current) => current?.filter((candidate) => candidate.id !== item.id));
      return { previous };
    },
    onError: (error, { item, search: at }, context) => {
      if (context) queryClient.setQueryData(listQueryFor("open", at.review_supplier).queryKey, context.previous);
      setErrors((current) => ({ ...current, [item.id]: errorTitle(error) }));
      // Bring the question back so its error is seen next to its answers.
      onSearch(withId(at, item.id), { replace: true });
    },
    onSuccess: (_data, { item }) => {
      setErrors((current) => Object.fromEntries(Object.entries(current).filter(([id]) => id !== item.id)));
    },
    onSettled: (_data, _error, { item }) => {
      void queryClient.invalidateQueries({ queryKey: ["review"] });
      if (item.subject_link?.route === "/items/$id") {
        void queryClient.invalidateQueries({ queryKey: ["item", item.subject_link.params.id] });
      }
      // A matched supplier line leaves Items' count and joins an item's prices.
      if (item.kind === "item_match") {
        void queryClient.invalidateQueries({ queryKey: ["catalog-items"] });
        void queryClient.invalidateQueries({ queryKey: ["items"] });
        void queryClient.invalidateQueries({ queryKey: ["price-history"] });
      }
    },
  });

  // A dismissed item match asked again opens in the open list, ready to answer (#800).
  const reopen = useMutation<ReviewItem, unknown, ReviewItem>({
    mutationFn: async (item): Promise<ReviewItem> => {
      const { data } = await apiClient.POST("/review/{item_id}/reopen", { params: { path: { item_id: item.id } } });
      if (data === undefined) throw new Error("The API returned no review item");
      return data;
    },
    onError: (error, item) => {
      setErrors((current) => ({ ...current, [item.id]: errorTitle(error) }));
    },
    onSuccess: (_data, item) => {
      void queryClient.invalidateQueries({ queryKey: ["review"] });
      void queryClient.invalidateQueries({ queryKey: ["catalog-items"] });
      const next = withId(search, item.id);
      delete next.review_status;
      onSearch(next, { replace: true });
    },
  });

  // The answered question fades out of the list, then leaves it and the next one opens.
  function answer(item: ReviewItem, payload: ResolvePayload): void {
    const index = ordered.findIndex((candidate) => candidate.id === item.id);
    const next = index === -1 ? ordered[0] : (ordered[index + 1] ?? ordered[index - 1]);
    setLeaving(item.id);
    window.setTimeout(() => {
      resolve.mutate({ item, payload, search });
      setLeaving(null);
      onSearch(withId(search, next?.id), { replace: true });
    }, EXIT_MS);
  }

  const filtered =
    search.review_kind !== undefined || search.subject_type !== undefined || search.review_supplier !== undefined;
  const supplierName = items.find((item) => item.names.supplier_name !== null)?.names.supplier_name ?? "this supplier";
  const subtitle = listQuery.isPending
    ? "Questions APRON will not guess. Each answer unblocks the work behind it."
    : status === "open"
      ? `${questions(items.length)} APRON will not guess. Each answer unblocks the work behind it.`
      : `${questions(items.length)} ${status === "resolved" ? "answered" : "dismissed"}.`;

  function renderBody(): ReactElement | null {
    if (listQuery.isPending) return <QueueSkeleton />;
    if (items.length === 0 && selected === undefined) {
      if (listQuery.isError) return null;
      return status === "open" && !filtered ? (
        <EmptyState
          title="Nothing to check"
          reason="APRON asks here when it will not guess: a pack size, whether a price includes tax, a sender it cannot verify, an invoice above the agreed price, a contract date coming up. Bringing in quotes and invoices fills this queue."
          actions={
            <Link className={buttonClass("secondary", "sm")} to="/documents">
              Bring in documents
            </Link>
          }
        />
      ) : (
        <EmptyState
          title="No questions match this view"
          reason={status === "open" ? "Every question of this type is answered." : `Nothing has been ${status === "resolved" ? "answered" : "dismissed"} yet.`}
          actions={
            <button type="button" className={buttonClass("secondary", "sm")} onClick={() => { onSearch({}); }}>
              Show open questions
            </button>
          }
        />
      );
    }
    return (
      <div className="mt-4 grid overflow-hidden rounded-[10px] border border-line lg:min-h-[470px] lg:grid-cols-[340px_1fr]">
        <div className={`min-w-0 lg:border-r lg:border-line ${search.id === undefined ? "" : "hidden lg:block"}`}>
          {groups.map((group) => (
            <section key={group.blocks} aria-labelledby={`review-group-${group.blocks}`}>
              <h2
                id={`review-group-${group.blocks}`}
                className="flex justify-between px-4 pb-1.5 pt-3 text-[10px] font-normal uppercase tracking-[0.09em] text-dim"
              >
                <span>{REVIEW_BLOCKS[group.blocks]}</span>
                <span>{group.items.length}</span>
              </h2>
              <ul>
                {group.items.map((item) => {
                  const described = describeReview(item);
                  const current = item.id === selected?.id;
                  return (
                    <li key={item.id}>
                      <button
                        type="button"
                        data-testid={`review-row-${item.id}`}
                        aria-current={current ? "true" : undefined}
                        onClick={() => {
                          onSearch(withId(search, item.id));
                        }}
                        className={`block w-full border-b border-[#161616] px-4 py-2.5 text-left text-xs transition-opacity duration-150 ease-soft hover:bg-sur ${
                          current ? "bg-[#111] shadow-[inset_2px_0_0_var(--color-need)]" : ""
                        } ${leaving === item.id ? "opacity-0" : ""}`}
                      >
                        <span className="block font-medium leading-snug text-fg">{described.question}</span>
                        <span className="text-[11px] text-dim">
                          {[described.context, reviewAge(item.age_days)].filter((part) => part !== null).join(" · ")}
                        </span>
                      </button>
                    </li>
                  );
                })}
              </ul>
            </section>
          ))}
        </div>
        <div className={`min-w-0 ${search.id === undefined ? "hidden lg:block" : ""}`}>
          {selected === undefined ? (
            single.isError ? (
              <div className="px-5 py-4">
                <EmptyState
                  title="This question is not in your queue"
                  reason="It may have been answered by someone else, or it belongs to another role."
                  actions={
                    <button type="button" className={buttonClass("secondary", "sm")} onClick={() => { onSearch(withId(search, undefined)); }}>
                      Back to questions
                    </button>
                  }
                />
              </div>
            ) : (
              <div role="status" aria-label="Loading question" className="space-y-3 px-5 py-4">
                <Skeleton className="h-2 w-40" />
                <Skeleton className="h-4 w-3/5" />
                <Skeleton className="h-2.5 w-4/5" />
              </div>
            )
          ) : (
            <ReviewDetail
              key={selected.id}
              item={selected}
              disabled={
                leaving === selected.id ||
                (resolve.isPending && resolve.variables.item.id === selected.id) ||
                (reopen.isPending && reopen.variables.id === selected.id)
              }
              error={errors[selected.id] ?? null}
              onResolve={(payload) => {
                answer(selected, payload);
              }}
              onReopen={() => {
                reopen.mutate(selected);
              }}
              onBack={() => {
                onSearch(withId(search, undefined));
              }}
            />
          )}
        </div>
      </div>
    );
  }

  return (
    <section aria-labelledby="review-heading" className="max-w-6xl">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 id="review-heading" className="text-lg font-semibold">
            Check
          </h1>
          <p className="mt-0.5 text-xs text-mut">{subtitle}</p>
        </div>
        <select
          aria-label="Status filter"
          className={`${buttonClass("secondary", "sm")} bg-bg`}
          value={status}
          onChange={(event) => {
            const value = event.target.value;
            const next = withId(search, undefined);
            delete next.review_status;
            onSearch(value === "resolved" || value === "dismissed" ? { ...next, review_status: value } : next, {
              replace: true,
            });
          }}
        >
          <option value="open">Open</option>
          <option value="resolved">Answered</option>
          <option value="dismissed">Dismissed</option>
        </select>
      </div>
      {filtered ? (
        <p className="mt-2 text-xs text-mut">
          Showing {search.review_kind === undefined ? "" : `${REVIEW_KIND_LABELS[search.review_kind].toLowerCase()} `}questions
          {search.subject_type === undefined ? "" : ` about ${search.subject_type.replaceAll("_", " ")}s`}
          {search.review_supplier === undefined ? "" : ` about ${supplierName}`}.{" "}
          <button
            type="button"
            className="text-fg underline"
            onClick={() => {
              onSearch(search.review_status === undefined ? {} : { review_status: search.review_status }, { replace: true });
            }}
          >
            Show all
          </button>
        </p>
      ) : null}
      {listQuery.isError ? (
        <ErrorState
          message={errorTitle(listQuery.error)}
          stale={listQuery.data !== undefined}
          onRetry={() => {
            void listQuery.refetch();
          }}
        />
      ) : null}
      {renderBody()}
    </section>
  );
}
