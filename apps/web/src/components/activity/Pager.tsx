import type { ReactElement } from "react";

import { buttonClass } from "@/components/ui/button";

export const PAGE_SIZE = 50;

export type PagerProps = {
  label: string;
  total: number;
  offset: number;
  limit?: number;
  onOffset: (offset: number) => void;
};

/** Previous / next over an API page, with the range shown against the total. */
export function Pager({ label, total, offset, limit = PAGE_SIZE, onOffset }: PagerProps): ReactElement | null {
  if (total === 0) return null;
  const first = Math.min(offset + 1, total);
  const last = Math.min(offset + limit, total);
  return (
    <nav aria-label={`${label} pages`} className="mt-3 flex items-center gap-3 text-xs text-mut">
      <span>
        {first.toLocaleString("en-US")} to {last.toLocaleString("en-US")} of {total.toLocaleString("en-US")}
      </span>
      <button
        type="button"
        disabled={offset === 0}
        onClick={() => {
          onOffset(Math.max(0, offset - limit));
        }}
        className={buttonClass("secondary", "sm")}
      >
        Previous
      </button>
      <button
        type="button"
        disabled={offset + limit >= total}
        onClick={() => {
          onOffset(offset + limit);
        }}
        className={buttonClass("secondary", "sm")}
      >
        Next
      </button>
    </nav>
  );
}
