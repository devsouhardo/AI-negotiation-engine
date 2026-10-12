import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { ReactElement } from "react";

import { isApiError } from "@/api/client";
import { buttonClass } from "@/components/ui/button";
import { StatusDot } from "@/components/ui/status";
import { apiClient } from "@/lib/apiClient";

import type { Unmapped } from "./queries";

type Answer = { line: Unmapped; same: boolean };

function errorTitle(error: unknown): string {
  if (isApiError(error)) return error.title;
  return error instanceof Error && error.message !== "" ? error.message : "no answer from the server";
}

/**
 * "Is this the same item?": supplier lines APRON could not match for sure whose match
 * question proposes this item. Same item answers that question as Check would (link_item);
 * Not this drops the proposal and leaves the question open in Check. Hidden when none.
 */
export function SameItemSuggestions({ itemId }: { itemId: string }): ReactElement | null {
  const queryClient = useQueryClient();
  const suggestions = useQuery({
    queryKey: ["catalog-items", "unmapped", itemId],
    queryFn: async (): Promise<Unmapped[]> => {
      const { data } = await apiClient.GET("/catalog-items/unmapped", {
        params: { query: { candidate_item_id: itemId } },
      });
      return data ?? [];
    },
  });
  const answer = useMutation({
    mutationFn: async ({ line, same }: Answer): Promise<void> => {
      if (!same) {
        await apiClient.POST("/catalog-items/{catalog_item_id}/reject-candidate", {
          params: { path: { catalog_item_id: line.id } },
          body: { canonical_item_id: itemId },
        });
        return;
      }
      if (line.review_item_id === null) throw new Error("This line has no open question");
      await apiClient.POST("/review/{item_id}/resolve", {
        params: { path: { item_id: line.review_item_id } },
        body: { action: "link_item", canonical_item_id: itemId },
      });
    },
    onSettled: async (_data, _error, { same }) => {
      const keys = same
        ? [["catalog-items"], ["review"], ["items"], ["item", itemId], ["price-history", itemId], ["comparison"]]
        : [["catalog-items"], ["review"]];
      await Promise.all(keys.map((queryKey) => queryClient.invalidateQueries({ queryKey })));
    },
  });

  const lines = suggestions.data ?? [];
  if (lines.length === 0) return null;
  const busy = answer.isPending ? answer.variables.line.id : undefined;
  const failed = answer.isError ? answer.variables.line.id : undefined;

  return (
    <section aria-labelledby="same-item-heading" className="mt-[18px]">
      <h3
        id="same-item-heading"
        className="flex items-baseline justify-between border-b border-line pb-1.5 text-[12.5px] font-semibold"
      >
        Is this the same item?
        <span className="text-[11px] font-normal text-dim">supplier lines APRON could not match for sure</span>
      </h3>
      <ul className="text-xs">
        {lines.map((line) => {
          const named = `${line.description} from ${line.supplier_name}`;
          return (
            <li key={line.id} className="border-b border-[#161616] py-2 last:border-b-0">
              <div className="flex flex-wrap items-center gap-x-2 gap-y-1.5">
                <StatusDot tone="need">
                  <span className="sr-only">Needs you:</span>
                </StatusDot>
                <span className="min-w-0 flex-1">
                  &ldquo;{line.description}&rdquo; <span className="text-dim">{line.supplier_name}</span>
                </span>
                <button
                  type="button"
                  aria-label={`Not this: ${named}`}
                  className={buttonClass("secondary", "sm")}
                  disabled={busy === line.id}
                  onClick={() => {
                    answer.mutate({ line, same: false });
                  }}
                >
                  Not this
                </button>
                <button
                  type="button"
                  aria-label={`Same item: ${named}`}
                  className={buttonClass("need", "sm")}
                  disabled={busy === line.id}
                  onClick={() => {
                    answer.mutate({ line, same: true });
                  }}
                >
                  Same item
                </button>
              </div>
              {failed === line.id ? (
                <p role="alert" className="mt-1 text-[11.5px] text-bad">
                  Not saved: {errorTitle(answer.error)}
                </p>
              ) : null}
            </li>
          );
        })}
      </ul>
    </section>
  );
}
