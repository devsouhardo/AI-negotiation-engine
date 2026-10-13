import { useQuery } from "@tanstack/react-query";
import type { ReactElement } from "react";
import { useState } from "react";

import type { components } from "@/api/types";
import { ClassifyReplyForm } from "@/components/negotiation/ClassifyReplyForm";
import { buttonClass } from "@/components/ui/button";
import { apiClient } from "@/lib/apiClient";
import { formatNumber } from "@/lib/format";
import { describeReview, type ReviewAnswer } from "@/lib/reviewKinds";

import { ItemMatchAnswer } from "./ItemMatchAnswer";

type ReviewItem = components["schemas"]["ReviewItemOut"];
export type ResolvePayload =
  | components["schemas"]["ConfirmPackAction"]
  | components["schemas"]["ConfirmTaxAction"]
  | components["schemas"]["AttributeSupplierAction"]
  | components["schemas"]["LinkItemAction"]
  | components["schemas"]["AcknowledgeAction"]
  | components["schemas"]["NoticeSentAction"]
  | components["schemas"]["ClassifyReplyManualAction"]
  | components["schemas"]["DiscardAction"];

export type ResolveActionProps = {
  item: ReviewItem;
  onResolve: (payload: ResolvePayload) => void;
  disabled?: boolean;
};

type SupplierOption = { id: string; name: string };

const FIELD =
  "inline-flex items-center gap-1.5 rounded-md border border-line px-2 py-1 text-xs text-dim focus-within:border-fg";
const INPUT = "bg-transparent text-fg focus:outline-none disabled:opacity-40";
const CONTROL =
  "rounded-md border border-line bg-bg px-2 py-1 text-xs text-fg placeholder:text-dim focus:border-fg focus:outline-none disabled:opacity-40";

/**
 * The answers one question accepts, each a button that says what it does. A value an
 * answer needs (units, a rate, a supplier, a date, a reason) sits next to its button.
 */
export function ResolveAction({
  item,
  onResolve,
  disabled = false,
}: ResolveActionProps): ReactElement {
  const { answers } = describeReview(item);
  const [units, setUnits] = useState("");
  const [taxRate, setTaxRate] = useState("");
  const [supplierId, setSupplierId] = useState("");
  const [noticeSentOn, setNoticeSentOn] = useState("");
  const [dismissReason, setDismissReason] = useState("");
  const suppliers = useQuery({
    queryKey: ["suppliers", "review-action"],
    enabled: answers.some((answer) => answer.action === "attribute_supplier"),
    queryFn: async (): Promise<SupplierOption[]> => {
      const { data } = await apiClient.GET("/suppliers", {
        params: { query: { limit: 100 } },
      });
      return (data?.items ?? []).map((supplier) => ({
        id: supplier.id,
        name: supplier.name,
      }));
    },
  });

  function render(answer: ReviewAnswer, primary: boolean): ReactElement {
    const look = buttonClass(primary ? "primary" : "secondary", "sm");
    switch (answer.action) {
      case "confirm_proposed_pack":
        // No units sent: the API confirms the units the pack already holds.
        return (
          <button
            type="button"
            className={look}
            disabled={disabled}
            onClick={() => {
              onResolve({ action: "confirm_pack" });
            }}
          >
            {answer.label}
          </button>
        );
      case "confirm_pack": {
        const parsed = Number(units);
        const valid = units.trim() !== "" && Number.isFinite(parsed) && parsed > 0;
        const packName = item.names.pack_name ?? "pack";
        const unit = item.names.base_unit ?? "units";
        return (
          <div className="flex flex-wrap items-center gap-2">
            <label className={FIELD}>
              1 {packName} =
              <input
                aria-label="Units per pack"
                className={`${INPUT} w-20`}
                type="number"
                min="0"
                step="any"
                value={units}
                onChange={(event) => {
                  setUnits(event.target.value);
                }}
                disabled={disabled}
              />
              {unit}
            </label>
            <button
              type="button"
              className={look}
              disabled={disabled || !valid}
              onClick={() => {
                onResolve({ action: "confirm_pack", units_per_pack: parsed });
              }}
            >
              {valid ? `${answer.label}: 1 ${packName} = ${formatNumber(units.trim())} ${unit}` : answer.label}
            </button>
          </div>
        );
      }
      case "tax_excluded":
        return (
          <button
            type="button"
            className={look}
            disabled={disabled}
            onClick={() => {
              onResolve({ action: "confirm_tax", tax_included: false });
            }}
          >
            {answer.label}
          </button>
        );
      case "tax_included": {
        // An included-tax price needs its rate (a fraction, 0.1 for 10%) to be reduced to ex-tax.
        const parsed = Number(taxRate);
        const valid = taxRate.trim() !== "" && Number.isFinite(parsed) && parsed >= 0 && parsed <= 1;
        return (
          <div className="flex flex-wrap items-center gap-2">
            <label className={FIELD}>
              Rate
              <input
                aria-label="Tax rate"
                className={`${INPUT} w-16`}
                type="number"
                min="0"
                max="1"
                step="any"
                placeholder="0.1"
                value={taxRate}
                onChange={(event) => {
                  setTaxRate(event.target.value);
                }}
                disabled={disabled}
              />
            </label>
            <button
              type="button"
              className={look}
              disabled={disabled || !valid}
              onClick={() => {
                onResolve({ action: "confirm_tax", tax_included: true, tax_rate: taxRate.trim() });
              }}
            >
              {answer.label}
            </button>
          </div>
        );
      }
      case "attribute_supplier": {
        const chosen = suppliers.data?.find((supplier) => supplier.id === supplierId);
        return (
          <div className="flex flex-wrap items-center gap-2">
            <select
              aria-label="Supplier"
              className={`${CONTROL} min-w-44`}
              value={supplierId}
              onChange={(event) => {
                setSupplierId(event.target.value);
              }}
              disabled={disabled || suppliers.isPending}
            >
              <option value="">Choose supplier</option>
              {(suppliers.data ?? []).map((supplier) => (
                <option key={supplier.id} value={supplier.id}>
                  {supplier.name}
                </option>
              ))}
            </select>
            <button
              type="button"
              className={look}
              disabled={disabled || chosen === undefined}
              onClick={() => {
                onResolve({ action: "attribute_supplier", supplier_id: supplierId });
              }}
            >
              {chosen === undefined ? answer.label : `It is from ${chosen.name}`}
            </button>
          </div>
        );
      }
      case "classify_reply":
        return <ClassifyReplyForm idPrefix={item.id} onClassify={onResolve} disabled={disabled} />;
      case "link_item":
        return <ItemMatchAnswer item={item} onResolve={onResolve} disabled={disabled} />;
      case "acknowledge":
        return (
          <button
            type="button"
            className={look}
            disabled={disabled}
            onClick={() => {
              onResolve({ action: "acknowledge" });
            }}
          >
            {answer.label}
          </button>
        );
      case "notice_sent":
        return (
          <div className="flex flex-wrap items-center gap-2">
            <label className={FIELD}>
              Sent on
              <input
                aria-label="Notice sent on"
                className={INPUT}
                type="date"
                value={noticeSentOn}
                onChange={(event) => {
                  setNoticeSentOn(event.target.value);
                }}
                disabled={disabled}
              />
            </label>
            <button
              type="button"
              className={look}
              disabled={disabled || noticeSentOn === ""}
              onClick={() => {
                onResolve({ action: "notice_sent", sent_on: noticeSentOn });
              }}
            >
              {answer.label}
            </button>
          </div>
        );
      case "discard":
        return (
          <div className="flex flex-wrap items-center gap-2">
            <input
              aria-label="Dismiss reason"
              className={`${CONTROL} w-44`}
              placeholder="Reason"
              value={dismissReason}
              onChange={(event) => {
                setDismissReason(event.target.value);
              }}
              disabled={disabled}
            />
            <button
              type="button"
              className={buttonClass("ghost", "sm")}
              disabled={disabled || dismissReason.trim() === ""}
              onClick={() => {
                onResolve({ action: "discard", reason: dismissReason.trim() });
              }}
            >
              {answer.label}
            </button>
          </div>
        );
    }
  }

  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
      {answers.map((answer, index) => (
        // An item match is a whole form, so it takes the row and Dismiss wraps under it.
        <div key={answer.action} className={answer.action === "link_item" ? "w-full" : undefined}>
          {render(answer, index === 0 && answer.action !== "discard")}
        </div>
      ))}
    </div>
  );
}
