import { createFileRoute } from "@tanstack/react-router";
import { useEffect } from "react";

import { ReviewQueue, type ReviewSearch } from "@/components/review/ReviewQueue";
import { isReviewKind } from "@/lib/reviewKinds";

export const Route = createFileRoute("/review")({
  validateSearch: (search): ReviewSearch => {
    const next: ReviewSearch = {};
    // `item_id`, `kind` and `status` are accepted as the plain names a link may use.
    const id = search.id ?? search.item_id;
    const kind = search.review_kind ?? search.kind;
    const status = search.review_status ?? search.status;
    if (typeof id === "string" && id !== "") next.id = id;
    if (typeof kind === "string" && isReviewKind(kind)) next.review_kind = kind;
    if (status === "resolved" || status === "dismissed") next.review_status = status;
    if (typeof search.subject_type === "string" && search.subject_type !== "") next.subject_type = search.subject_type;
    if (typeof search.review_supplier === "string" && search.review_supplier !== "") next.review_supplier = search.review_supplier;
    return next;
  },
  component: Review,
});

export function Review() {
  const search = Route.useSearch();
  const navigate = Route.useNavigate();
  useEffect(() => {
    document.title = "Check · APRON";
  }, []);

  return (
    <ReviewQueue
      search={search}
      onSearch={(next, options) => {
        void navigate({ search: next, replace: options?.replace ?? false });
      }}
    />
  );
}
