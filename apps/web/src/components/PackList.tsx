import type { ReactElement } from "react";
import { useState } from "react";

import type { components } from "@/api/types";
import { buttonClass } from "@/components/ui/button";
import { StatusDot } from "@/components/ui/status";
import { formatNumber } from "@/lib/format";
import { formatTenantDay } from "@/lib/tenantTime";

type ItemPack = components["schemas"]["ItemPackOut"];

const INVALID_UNITS = "Units per pack must be a number above 0.";

/** A typed pack size the API can take: digits with an optional decimal part, above zero. */
export function validUnits(text: string): boolean {
  return /^\d+(\.\d+)?$/u.test(text) && Number(text) > 0;
}

/** The API's stored decimal as a person would type it: "1000.000000" reads "1000". */
function typed(units: string | null): string {
  return units === null ? "" : units.includes(".") ? units.replace(/\.?0+$/u, "") : units;
}

/** What an unconfirmed pack holds back (golden rule 6), naming the suppliers whose prices wait on it. */
function heldBack(pack: string, suppliers: readonly string[]): string {
  const [only] = suppliers;
  if (suppliers.length === 0 || only === undefined) return `so ${pack} prices are not compared`;
  if (suppliers.length === 1) return `so ${only}'s ${pack} prices are not compared`;
  return `so ${pack} prices from ${suppliers.join(" and ")} are not compared`;
}

export type PackListProps = {
  packs: readonly ItemPack[];
  baseUnit: string;
  timezone: string | undefined;
  /** Suppliers with a price in each pack, by pack id, read from the item's price history. */
  suppliersByPack: ReadonlyMap<string, readonly string[]>;
  /** The pack whose confirm is in flight. */
  confirming: string | undefined;
  /** A confirm the API refused, shown under that pack's field. */
  error: { packId: string; message: string } | null;
  onConfirm: (pack: ItemPack, unitsPerPack: string) => void;
};

/**
 * An item's packs: a confirmed one says who confirmed it and when; an unconfirmed one
 * asks for its size beside Confirm and says which prices wait on it.
 */
export function PackList({
  packs,
  baseUnit,
  timezone,
  suppliersByPack,
  confirming,
  error,
  onConfirm,
}: PackListProps): ReactElement {
  const [units, setUnits] = useState<Record<string, string>>({});
  const [invalid, setInvalid] = useState<Record<string, boolean>>({});

  if (packs.length === 0) return <p className="py-2 text-xs text-dim">Priced per {baseUnit}, no packs.</p>;

  return (
    <ul className="text-xs">
      {packs.map((pack) => {
        if (pack.confirmed) {
          const by = [
            pack.confirmed_by_name ?? null,
            pack.confirmed_at === null ? null : formatTenantDay(pack.confirmed_at, timezone),
          ].filter((part) => part !== null);
          return (
            <li key={pack.id} className="flex flex-wrap items-center gap-2 border-b border-[#161616] py-2">
              <span className="font-mono sm:w-[170px]">
                {pack.pack_name} = {formatNumber(pack.units_per_pack)} {baseUnit}
              </span>
              <StatusDot tone="ok">confirmed</StatusDot>
              {by.length > 0 ? <span className="text-dim">by {by.join(", ")}</span> : null}
            </li>
          );
        }
        const value = units[pack.id] ?? typed(pack.units_per_pack);
        const fieldId = `pack-units-${pack.id}`;
        const message = invalid[pack.id]
          ? INVALID_UNITS
          : error?.packId === pack.id
            ? `Not saved: ${error.message}`
            : null;
        return (
          <li key={pack.id} className="border-b border-[#161616] py-2 last:border-b-0">
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-mono sm:w-[170px]">
                {pack.pack_name} = ? {baseUnit}
              </span>
              <input
                id={fieldId}
                aria-label={`Units per pack for ${pack.pack_name}`}
                aria-invalid={message === null ? undefined : true}
                aria-describedby={message === null ? undefined : `${fieldId}-error`}
                className={`w-[84px] rounded-md border bg-bg px-2 py-0.5 text-[11.5px] text-fg focus:border-fg focus:outline-none ${message === null ? "border-line" : "border-bad"}`}
                inputMode="decimal"
                value={value}
                onChange={(event) => {
                  setUnits((current) => ({ ...current, [pack.id]: event.target.value }));
                  setInvalid((current) => ({ ...current, [pack.id]: false }));
                }}
              />
              <span className="text-dim">
                {baseUnit} per {pack.pack_name}
              </span>
              <button
                type="button"
                className={buttonClass("need", "sm")}
                disabled={confirming === pack.id}
                onClick={() => {
                  const entered = value.trim();
                  if (!validUnits(entered)) {
                    setInvalid((current) => ({ ...current, [pack.id]: true }));
                    return;
                  }
                  onConfirm(pack, entered);
                }}
              >
                {confirming === pack.id ? "Confirming" : "Confirm"}
              </button>
            </div>
            {message === null ? null : (
              <p id={`${fieldId}-error`} className="mt-1 text-[11.5px] text-bad">
                {message}
              </p>
            )}
            <p className="mt-1 flex flex-wrap items-center gap-1.5 text-[11.5px] text-mut">
              <StatusDot tone="need">not confirmed</StatusDot>
              {heldBack(pack.pack_name, suppliersByPack.get(pack.id) ?? [])}
            </p>
          </li>
        );
      })}
    </ul>
  );
}
