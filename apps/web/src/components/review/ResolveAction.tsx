import { useQuery } from "@tanstack/react-query";
import type { ReactElement } from "react";
import { useState } from "react";

import type { components } from "@/api/types";
import { ClassifyReplyForm } from "@/components/negotiation/ClassifyReplyForm";
import { apiClient } from "@/lib/apiClient";

type ReviewItem = components["schemas"]["ReviewItemOut"];
export type ResolvePayload =
  | components["schemas"]["ConfirmPackAction"]
  | components["schemas"]["ConfirmTaxAction"]
  | components["schemas"]["AttributeSupplierAction"]
  | components["schemas"]["AcknowledgeAction"]
  | components["schemas"]["NoticeSentAction"]
  | components["schemas"]["ClassifyReplyManualAction"]
  | components["schemas"]["DiscardAction"];

export type ResolveActionProps = {
  item: ReviewItem;
  sourceHref: string;
  onResolve: (payload: ResolvePayload) => void;
  disabled?: boolean;
};

type SupplierOption = { id: string; name: string };

export function ResolveAction({
  item,
  sourceHref,
  onResolve,
  disabled = false,
}: ResolveActionProps): ReactElement {
  const [unitsPerPack, setUnitsPerPack] = useState("");
  const [taxIncluded, setTaxIncluded] = useState<"included" | "excluded" | "">(
    "",
  );
  const [taxRate, setTaxRate] = useState("");
  const [supplierId, setSupplierId] = useState("");
  const [noticeSentOn, setNoticeSentOn] = useState("");
  const [dismissReason, setDismissReason] = useState("");
  const isContractAlert =
    item.kind === "contract_renewal" || item.kind === "contract_expiry";
  const suppliers = useQuery({
    queryKey: ["suppliers", "review-action"],
    enabled: item.kind === "sender_mismatch",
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

  function discard(): void {
    onResolve({ action: "discard", reason: dismissReason.trim() });
  }

  function renderPrimaryAction(): ReactElement {
    if (item.kind === "pack_unresolved") {
      const parsedUnits = Number(unitsPerPack);
      const validUnits = Number.isFinite(parsedUnits) && parsedUnits > 0;
      return (
        <div className="flex flex-wrap items-end gap-2">
          <label className="grid gap-1 text-[11px] text-mut">
            Units per pack
            <input
              aria-label="Units per pack"
              className="w-24 border border-line bg-bg px-2 py-1 text-xs text-fg"
              type="number"
              min="0"
              step="any"
              value={unitsPerPack}
              onChange={(event) => {
                setUnitsPerPack(event.target.value);
              }}
              disabled={disabled}
            />
          </label>
          <button
            type="button"
            className="border border-fg px-2 py-1 text-xs hover:bg-fg hover:text-bg disabled:cursor-not-allowed disabled:opacity-50"
            disabled={disabled || !validUnits}
            onClick={() => {
              onResolve({
                action: "confirm_pack",
                units_per_pack: parsedUnits,
              });
            }}
          >
            Confirm pack
          </button>
        </div>
      );
    }

    if (item.kind === "tax_unresolved") {
      // An included-tax price needs its rate (a fraction, 0.1 for 10%) to be
      // reduced to ex-tax; without it the line stays blocked.
      const parsedRate = Number(taxRate);
      const validRate =
        taxRate.trim() !== "" &&
        Number.isFinite(parsedRate) &&
        parsedRate >= 0 &&
        parsedRate <= 1;
      const canConfirm =
        taxIncluded === "excluded" || (taxIncluded === "included" && validRate);
      return (
        <fieldset className="flex flex-wrap items-center gap-3">
          <legend className="sr-only">Tax treatment</legend>
          <label className="flex items-center gap-1 text-xs">
            <input
              type="radio"
              name={`tax-treatment-${item.id}`}
              aria-label="Tax included"
              checked={taxIncluded === "included"}
              onChange={() => {
                setTaxIncluded("included");
              }}
              disabled={disabled}
            />
            Tax included
          </label>
          <label className="flex items-center gap-1 text-xs">
            <input
              type="radio"
              name={`tax-treatment-${item.id}`}
              aria-label="Tax excluded"
              checked={taxIncluded === "excluded"}
              onChange={() => {
                setTaxIncluded("excluded");
              }}
              disabled={disabled}
            />
            Tax excluded
          </label>
          {taxIncluded === "included" ? (
            <label className="grid gap-1 text-[11px] text-mut">
              Tax rate
              <input
                aria-label="Tax rate"
                className="w-24 border border-line bg-bg px-2 py-1 text-xs text-fg"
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
          ) : null}
          <button
            type="button"
            className="border border-fg px-2 py-1 text-xs hover:bg-fg hover:text-bg disabled:cursor-not-allowed disabled:opacity-50"
            disabled={disabled || !canConfirm}
            onClick={() => {
              onResolve(
                taxIncluded === "included"
                  ? {
                      action: "confirm_tax",
                      tax_included: true,
                      tax_rate: taxRate.trim(),
                    }
                  : { action: "confirm_tax", tax_included: false },
              );
            }}
          >
            Confirm tax
          </button>
        </fieldset>
      );
    }

    if (item.kind === "sender_mismatch") {
      return (
        <div className="flex flex-wrap items-end gap-2">
          <label className="grid gap-1 text-[11px] text-mut">
            Supplier
            <select
              aria-label="Supplier"
              className="min-w-44 border border-line bg-bg px-2 py-1 text-xs text-fg"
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
          </label>
          <button
            type="button"
            className="border border-fg px-2 py-1 text-xs hover:bg-fg hover:text-bg disabled:cursor-not-allowed disabled:opacity-50"
            disabled={disabled || supplierId === ""}
            onClick={() => {
              onResolve({
                action: "attribute_supplier",
                supplier_id: supplierId,
              });
            }}
          >
            Attribute supplier
          </button>
        </div>
      );
    }

    if (isContractAlert) {
      return (
        <div className="flex flex-wrap items-end gap-2">
          <button
            type="button"
            className="border border-fg px-2 py-1 text-xs hover:bg-fg hover:text-bg disabled:cursor-not-allowed disabled:opacity-50"
            disabled={disabled}
            onClick={() => {
              onResolve({ action: "acknowledge" });
            }}
          >
            Acknowledge
          </button>
          {item.kind === "contract_renewal" ? (
            <>
              <label className="grid gap-1 text-[11px] text-mut">
                Notice sent on
                <input
                  aria-label="Notice sent on"
                  className="border border-line bg-bg px-2 py-1 text-xs text-fg"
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
                className="border border-fg px-2 py-1 text-xs hover:bg-fg hover:text-bg disabled:cursor-not-allowed disabled:opacity-50"
                disabled={disabled || noticeSentOn === ""}
                onClick={() => {
                  onResolve({ action: "notice_sent", sent_on: noticeSentOn });
                }}
              >
                Notice sent
              </button>
            </>
          ) : null}
          <a
            className="border border-line px-2 py-1 text-xs underline"
            href={sourceHref}
          >
            Open
          </a>
        </div>
      );
    }

    if (item.kind === "item_match") {
      return (
        <a
          className="border border-line px-2 py-1 text-xs underline"
          href={sourceHref}
        >
          Map this item
        </a>
      );
    }

    if (
      item.kind === "low_confidence_extraction" &&
      item.subject_type === "negotiation_message" &&
      item.reason === "reply_classification"
    ) {
      return (
        <ClassifyReplyForm
          idPrefix={item.id}
          onClassify={onResolve}
          disabled={disabled}
        />
      );
    }

    return (
      <a
        className="border border-line px-2 py-1 text-xs underline"
        href={sourceHref}
      >
        Open
      </a>
    );
  }

  return (
    <div className="flex flex-wrap items-center justify-end gap-2">
      {renderPrimaryAction()}
      {isContractAlert ? null : (
        <>
          <input
            aria-label="Dismiss reason"
            className="w-40 border border-line bg-bg px-2 py-1 text-xs text-fg"
            placeholder="Reason"
            value={dismissReason}
            onChange={(event) => {
              setDismissReason(event.target.value);
            }}
            disabled={disabled}
          />
          <button
            type="button"
            className="px-2 py-1 text-xs text-mut underline hover:text-fg disabled:cursor-not-allowed disabled:opacity-50"
            onClick={discard}
            disabled={disabled || dismissReason.trim() === ""}
          >
            Dismiss
          </button>
        </>
      )}
    </div>
  );
}
