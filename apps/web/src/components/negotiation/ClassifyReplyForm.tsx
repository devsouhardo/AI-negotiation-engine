import { useState } from "react";
import type { ReactElement } from "react";

import type { components } from "@/api/types";
import { buttonClass } from "@/components/ui/button";

export type ClassifyReplyPayload =
  components["schemas"]["ClassifyReplyManualAction"];
type ReplyKind = ClassifyReplyPayload["kind"];

const KINDS: { value: ReplyKind; label: string }[] = [
  { value: "accept", label: "Accept" },
  { value: "counter", label: "Counter" },
  { value: "reject", label: "Reject" },
  { value: "other", label: "Other" },
];

export type ClassifyReplyFormProps = {
  idPrefix: string;
  onClassify: (payload: ClassifyReplyPayload) => void;
  disabled?: boolean;
  /** "Not a counter?" (#785) offers accept, counter or decline only: "other" would strand the reply. */
  withOther?: boolean;
};

/** A human's classification of a supplier reply the automated checks refused. */
export function ClassifyReplyForm({
  idPrefix,
  onClassify,
  disabled = false,
  withOther = true,
}: ClassifyReplyFormProps): ReactElement {
  const [kind, setKind] = useState<ReplyKind | "">("");
  const [price, setPrice] = useState("");
  const parsedPrice = Number(price);
  const validPrice =
    price.trim() !== "" && Number.isFinite(parsedPrice) && parsedPrice > 0;
  const ready = kind !== "" && (kind !== "counter" || validPrice);

  return (
    <form
      aria-label="Classify reply"
      className="flex flex-wrap items-end gap-2"
      onSubmit={(event) => {
        event.preventDefault();
        if (!ready) return;
        onClassify(
          kind === "counter"
            ? {
                action: "classify_reply_manual",
                kind,
                counter_price: price.trim(),
              }
            : { action: "classify_reply_manual", kind },
        );
      }}
    >
      <fieldset className="flex flex-wrap items-center gap-3">
        <legend className="sr-only">Reply kind</legend>
        {KINDS.filter((option) => withOther || option.value !== "other").map((option) => (
          <label key={option.value} className="flex items-center gap-1 text-xs">
            <input
              type="radio"
              name={`${idPrefix}-reply-kind`}
              aria-label={option.label}
              checked={kind === option.value}
              onChange={() => {
                setKind(option.value);
              }}
              disabled={disabled}
            />
            {option.label}
          </label>
        ))}
      </fieldset>
      {kind === "counter" ? (
        <label className="grid gap-1 text-[11px] text-mut">
          Counter price
          <input
            aria-label="Counter price"
            className="w-24 rounded-md border border-line bg-bg px-2 py-1 text-xs text-fg"
            inputMode="decimal"
            value={price}
            onChange={(event) => {
              setPrice(event.target.value);
            }}
            disabled={disabled}
          />
        </label>
      ) : null}
      <button
        type="submit"
        className={buttonClass("secondary", "sm")}
        disabled={disabled || !ready}
      >
        Classify reply
      </button>
    </form>
  );
}
