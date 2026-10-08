import type { ReactElement } from "react";

import type { components } from "@/api/types";
import { formatPrice } from "@/lib/format";

import {
  ClassifyReplyForm,
  type ClassifyReplyPayload,
} from "./ClassifyReplyForm";

type NegotiationMessage = components["schemas"]["NegotiationMessageOut"];

export type SupplierReplyPanelProps = {
  message: NegotiationMessage | null;
  reviewItemId: string | null;
  onClassify: (payload: ClassifyReplyPayload) => void;
  disabled?: boolean;
};

function describe(key: string, value: unknown): string {
  if (key.endsWith("price") && typeof value === "string") {
    return `${key} ${formatPrice(value)}`;
  }
  return `${key} ${String(value)}`;
}

/** SUPPLIER_RESPONSE: the parsed reply, the checks it failed, and a manual classify form. */
export function SupplierReplyPanel({
  message,
  reviewItemId,
  onClassify,
  disabled = false,
}: SupplierReplyPanelProps): ReactElement {
  const classification = message?.classification ?? null;
  if (classification === null) {
    return (
      <p className="text-xs text-mut">
        Supplier reply received; classification in progress.
      </p>
    );
  }

  const { check_reasons: rawReasons, ...parsed } = classification;
  const reasons = Array.isArray(rawReasons)
    ? rawReasons.filter((reason): reason is string => typeof reason === "string")
    : [];

  return (
    <div className="grid gap-2">
      <p className="text-xs text-warn">
        Parsed reply:{" "}
        {Object.entries(parsed)
          .map(([key, value]) => describe(key, value))
          .join(", ")}
        .
      </p>
      {reasons.length > 0 ? (
        <ul aria-label="Failed checks" className="text-xs text-bad">
          {reasons.map((reason) => (
            <li key={reason}>{reason}</li>
          ))}
        </ul>
      ) : null}
      {reviewItemId !== null ? (
        <ClassifyReplyForm
          idPrefix={reviewItemId}
          onClassify={onClassify}
          disabled={disabled}
        />
      ) : (
        <p className="text-xs text-mut">Waiting for a human classification.</p>
      )}
    </div>
  );
}
