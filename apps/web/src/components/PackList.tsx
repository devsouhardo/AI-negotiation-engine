import type { ReactElement } from "react";
import { useState } from "react";

import type { components } from "@/api/types";
import { buttonClass } from "@/components/ui/button";
import { StatusDot } from "@/components/ui/status";
import { formatNumber } from "@/lib/format";

type ItemPack = components["schemas"]["ItemPackOut"];

export type PackListProps = {
  packs: readonly ItemPack[];
  baseUnit?: string;
  confirmingPackId?: string | undefined;
  error?: string | null;
  onConfirm?: (pack: ItemPack, unitsPerPack?: string) => void;
};

/** Why an unconfirmed pack holds its prices back from every comparison (golden rule 6). */
function unresolvedReason(pack: ItemPack): string {
  return pack.units_per_pack === null
    ? "Size unknown, so its prices are not compared."
    : "Size not confirmed, so its prices are not compared.";
}

export function PackList({
  packs,
  baseUnit,
  confirmingPackId,
  error,
  onConfirm,
}: PackListProps): ReactElement {
  const [units, setUnits] = useState<Record<string, string>>({});

  if (packs.length === 0) {
    return <span className="text-mut">Priced per unit, no packs</span>;
  }

  return (
    <div className="grid gap-2">
      <ul className="grid gap-1">
        {packs.map((pack) => {
          const unresolved = !pack.confirmed;
          const enteredUnits = units[pack.id] ?? "";
          return (
            <li key={pack.id} className="flex flex-wrap items-center gap-2">
              <span>
                {pack.pack_name}
                {pack.units_per_pack === null
                  ? ""
                  : ` = ${formatNumber(pack.units_per_pack)}${baseUnit === undefined ? "" : ` ${baseUnit}`}`}
              </span>
              {unresolved ? (
                // Here a person can confirm it (need, next to the button); in a list it is held (bad).
                <StatusDot
                  tone={onConfirm === undefined ? "bad" : "need"}
                  className="text-[11px]"
                >
                  {unresolvedReason(pack)}
                </StatusDot>
              ) : null}
              {unresolved && onConfirm !== undefined ? (
                <span className="flex items-center gap-1">
                  {pack.units_per_pack === null ? (
                    <input
                      aria-label={`Units per pack for ${pack.pack_name}`}
                      className="w-20 rounded-md border border-line bg-bg px-1.5 py-0.5 text-xs text-fg"
                      placeholder={baseUnit}
                      inputMode="decimal"
                      min="0.000001"
                      step="0.000001"
                      type="number"
                      value={enteredUnits}
                      onChange={(event) => {
                        setUnits((current) => ({
                          ...current,
                          [pack.id]: event.target.value,
                        }));
                      }}
                    />
                  ) : null}
                  <button
                    className={buttonClass("need", "sm")}
                    disabled={
                      confirmingPackId === pack.id ||
                      (pack.units_per_pack === null && enteredUnits === "")
                    }
                    type="button"
                    onClick={() => {
                      onConfirm(
                        pack,
                        pack.units_per_pack === null ? enteredUnits : undefined,
                      );
                    }}
                  >
                    {confirmingPackId === pack.id ? "Confirming" : "Confirm"}
                  </button>
                </span>
              ) : null}
            </li>
          );
        })}
      </ul>
      {error === null || error === undefined ? null : (
        <p role="alert" className="text-xs text-bad">
          {error}
        </p>
      )}
    </div>
  );
}
