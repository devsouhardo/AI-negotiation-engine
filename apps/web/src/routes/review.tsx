import { createFileRoute } from "@tanstack/react-router";
import { useEffect } from "react";

import { ReviewTable } from "@/components/review/ReviewTable";

export const Route = createFileRoute("/review")({
  component: Review,
});

export function Review() {
  useEffect(() => {
    document.title = "Review queue · APRON";
  }, []);

  return <ReviewTable />;
}
