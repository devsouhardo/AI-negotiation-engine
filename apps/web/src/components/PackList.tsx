import type { ReactElement } from "react";
import { useState } from "react";

import type { components } from "@/api/types";
import { formatNumber } from "@/lib/format";

type ItemPack = components["schemas"]["ItemPackOut"];

export type PackListProps = {
  packs: readonly ItemPack[];
  baseUnit?: string;
  confirmingPackId?: string | undefined;
  error?: string | null;
  onConfirm?: (pack: ItemPack, unitsPerPack?: string) => void;
};

function unresolvedReason(pack: ItemPack): string {
  if (pack.units_per_pack === null) return "units per pack is not confirmed";
  return "human confirmation is required";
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
    return <span className="text-mut">No packs recorded</span>;
  }

  return (
    <div className="grid gap-2">
      <ul className="grid gap-1">
        {packs.map((pack) => {
          const unresolved = !pack.confirmed;
          const enteredUnits = units[pack.id] ?? "";
          const quantity =
            pack.units_per_pack === null ? "unresolved" : formatNumber(pack.units_per_pack);
          return (
            <li key={pack.id} className="flex flex-wrap items-center gap-2">
              <span className={unresolved ? "text-bad" : "text-fg"}>
                {pack.pack_name} = {quantity}
                {baseUnit === undefined ? "" : ` ${baseUnit}`}
              </span>
              {unresolved ? (
                <span
                  className="text-[11px] text-bad"
                  title={unresolvedReason(pack)}
                >
                  unresolved: {unresolvedReason(pack)}
                </span>
              ) : null}
              {unresolved && onConfirm !== undefined ? (
                <span className="flex items-center gap-1">
                  {pack.units_per_pack === null ? (
                    <input
                      aria-label={`Units per pack for ${pack.pack_name}`}
                      className="w-20 border border-line bg-bg px-1 py-0.5 text-xs text-fg"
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
                    className="border border-line px-2 py-0.5 text-xs text-fg hover:bg-line disabled:cursor-not-allowed disabled:text-dim"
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
