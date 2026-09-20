import type { ReactElement } from "react";

import type { components } from "@/api/types";

type Confidence = components["schemas"]["OpportunityConfidence"];

const LABELS: Record<Confidence, string> = {
  verified: "Verified",
  probable: "Probable",
  unverified: "Unverified",
};

const COLORS: Record<Confidence, string> = {
  verified: "border-ok text-ok",
  probable: "border-warn text-warn",
  unverified: "border-bad text-bad",
};

export function ConfidenceBadge({
  confidence,
}: {
  confidence: Confidence;
}): ReactElement {
  return (
    <span
      className={`inline-flex border px-1.5 py-0.5 text-[10px] uppercase tracking-wide ${COLORS[confidence]}`}
    >
      {LABELS[confidence]}
    </span>
  );
}
