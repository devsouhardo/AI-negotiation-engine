import type { ReactElement } from "react";

import { Skeleton } from "@/components/ui/states";

/** An account page's shape while the session is checked: the mark, a title and two fields, no text. */
export function AccountSkeleton(): ReactElement {
  return (
    <div role="status" aria-label="Loading" className="min-h-screen bg-bg px-4 py-16">
      <span className="sr-only">Loading</span>
      <div className="mx-auto w-full max-w-[340px]">
        <Skeleton className="mb-[26px] h-3 w-14" />
        <Skeleton className="mb-6 h-5 w-32" />
        <Skeleton className="mb-2 h-2.5 w-12" />
        <Skeleton className="mb-3.5 h-[38px] w-full rounded-lg" />
        <Skeleton className="h-10 w-full rounded-lg" />
      </div>
    </div>
  );
}
