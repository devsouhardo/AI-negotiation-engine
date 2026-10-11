import type { ReactElement } from "react";

import type { components } from "@/api/types";

type DocumentStatus = components["schemas"]["DocumentStatus"];

const STATUS_LABELS: Record<DocumentStatus, string> = {
  received: "Received",
  parsed: "Parsed",
  classified: "Classified",
  extracted: "Extracted",
  review: "Review",
  quarantined: "Quarantined",
  failed: "Failed",
};

const STATUS_CLASSES: Record<DocumentStatus, string> = {
  received: "text-idle",
  parsed: "text-ok",
  classified: "text-ok",
  extracted: "text-ok",
  review: "text-need",
  quarantined: "text-bad",
  failed: "text-bad",
};

export type StatusBadgeProps = {
  status: DocumentStatus;
};

export function StatusBadge({ status }: StatusBadgeProps): ReactElement {
  return (
    <span
      className={`inline-flex items-center border border-current px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide ${STATUS_CLASSES[status]}`}
    >
      {STATUS_LABELS[status]}
    </span>
  );
}
