import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import type { ReactElement } from "react";

import { isApiError } from "@/api/client";
import type { components } from "@/api/types";
import { buttonClass } from "@/components/ui/button";
import { ErrorState } from "@/components/ui/states";
import { StatusDot } from "@/components/ui/status";
import { apiClient } from "@/lib/apiClient";
import { formatNumber } from "@/lib/format";

type Unmapped = components["schemas"]["UnmappedCatalogItemOut"];
type MapBody = components["schemas"]["CatalogItemMap"];
type Pack = components["schemas"]["ItemPackOut"];
type ItemOption = { id: string; name: string; baseUnit: string; packs: Pack[] };

const CREATE = "__create__";
const NO_PACK = "";
const NEW_PACK = "__new_pack__";

function packLabel(pack: Pack, baseUnit: string): string {
  return pack.confirmed
    ? `${pack.pack_name} (${formatNumber(pack.units_per_pack)} ${baseUnit})`
    : `${pack.pack_name} (unconfirmed)`;
}

/** An item's only confirmed pack is the likely one; the person still sees and can change it. */
function defaultPack(item: ItemOption | undefined): string {
  const confirmed = item?.packs.filter((pack) => pack.confirmed) ?? [];
  return confirmed.length === 1 && confirmed[0] !== undefined
    ? confirmed[0].id
    : NO_PACK;
}

export const UNMAPPED_QUERY_KEY = ["catalog-items", "unmapped"] as const;

function errorTitle(error: unknown): string {
  if (isApiError(error)) return error.title;
  if (error instanceof Error && error.message.trim() !== "")
    return error.message;
  return "The item could not be mapped";
}

type RowProps = {
  row: Unmapped;
  items: ItemOption[];
  focused: boolean;
};

function UnmappedRow({ row, items, focused }: RowProps): ReactElement {
  const queryClient = useQueryClient();
  const rowRef = useRef<HTMLTableRowElement>(null);
  const candidateIds = new Set(row.candidates.map((c) => c.canonical_item_id));
  const others = items.filter((item) => !candidateIds.has(item.id));
  const [target, setTarget] = useState<string>(
    row.candidates[0]?.canonical_item_id ?? CREATE,
  );
  const [name, setName] = useState(row.description);
  const [baseUnit, setBaseUnit] = useState("each");
  const [packName, setPackName] = useState("");
  const [unitsPerPack, setUnitsPerPack] = useState("");
  // null follows the picked item's default pack, which loads with the items.
  const [packChoice, setPackChoice] = useState<string | null>(null);
  const picked = items.find((item) => item.id === target);
  const pack = packChoice ?? defaultPack(picked);

  useEffect(() => {
    const element = rowRef.current;
    // jsdom has no scrollIntoView; browsers do.
    if (focused && element !== null && "scrollIntoView" in element)
      element.scrollIntoView({ block: "center" });
  }, [focused]);

  const mutation = useMutation({
    mutationFn: async (body: MapBody) => {
      // The client throws an ApiError on a problem response.
      const { data } = await apiClient.POST(
        "/catalog-items/{catalog_item_id}/map",
        { params: { path: { catalog_item_id: row.id } }, body },
      );
      return data;
    },
    onSuccess: async () => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: UNMAPPED_QUERY_KEY }),
        queryClient.invalidateQueries({ queryKey: ["items"] }),
        queryClient.invalidateQueries({ queryKey: ["review"] }),
      ]);
    },
  });

  const creating = target === CREATE;
  const unitsGiven = Number(unitsPerPack.trim()) > 0;
  const unitsValid = unitsPerPack.trim() === "" || unitsGiven;
  const canSubmit = creating
    ? name.trim() !== "" &&
      baseUnit.trim() !== "" &&
      unitsValid &&
      (unitsPerPack.trim() === "" || packName.trim() !== "")
    : target !== "" &&
      (pack !== NEW_PACK || (packName.trim() !== "" && unitsGiven));

  function submit(): void {
    if (!canSubmit) return;
    if (!creating) {
      const body: MapBody = { canonical_item_id: target };
      if (pack === NEW_PACK)
        body.new_pack = {
          pack_name: packName.trim(),
          units_per_pack: unitsPerPack.trim(),
        };
      else if (pack !== NO_PACK) body.item_pack_id = pack;
      mutation.mutate(body);
      return;
    }
    const create: NonNullable<MapBody["create_item"]> = {
      name: name.trim(),
      base_unit: baseUnit.trim(),
    };
    if (packName.trim() !== "") create.pack_name = packName.trim();
    if (unitsPerPack.trim() !== "") create.units_per_pack = unitsPerPack.trim();
    mutation.mutate({ create_item: create });
  }

  const packInputs = (
    <>
      <label className="grid gap-1 text-[11px] text-mut">
        {creating ? "Pack (optional)" : "Pack name"}
        <input
          aria-label={`Pack name for ${row.description}`}
          className="w-20 border border-line bg-bg px-2 py-1 text-xs text-fg"
          value={packName}
          placeholder="case"
          onChange={(event) => {
            setPackName(event.target.value);
          }}
          disabled={mutation.isPending}
        />
      </label>
      <label className="grid gap-1 text-[11px] text-mut">
        Units per pack
        <input
          aria-label={`Units per pack for ${row.description}`}
          className="w-20 border border-line bg-bg px-2 py-1 text-xs text-fg"
          type="number"
          min="0"
          step="any"
          value={unitsPerPack}
          onChange={(event) => {
            setUnitsPerPack(event.target.value);
          }}
          disabled={mutation.isPending}
        />
      </label>
    </>
  );

  const label = `Map ${row.description}`;
  return (
    <tr
      ref={rowRef}
      id={`map-${row.id}`}
      className={`border-b border-line/60 align-top ${focused ? "bg-line" : ""}`}
    >
      <td className="py-3 pr-4">{row.description}</td>
      <td className="py-3 pr-4">{row.supplier_name}</td>
      <td className="whitespace-nowrap py-3 pr-4 font-mono text-[11px] text-mut">
        {row.supplier_sku ?? ""}
      </td>
      <td className="py-3">
        <form
          aria-label={label}
          className="flex flex-wrap items-end gap-2"
          onSubmit={(event) => {
            event.preventDefault();
            submit();
          }}
        >
          <label className="grid gap-1 text-[11px] text-mut">
            Same as
            <select
              aria-label={`Canonical item for ${row.description}`}
              className="border border-line bg-bg px-2 py-1 text-xs text-fg"
              value={target}
              onChange={(event) => {
                setTarget(event.target.value);
                setPackChoice(null);
              }}
              disabled={mutation.isPending}
            >
              {row.candidates.map((candidate) => (
                <option
                  key={candidate.canonical_item_id}
                  value={candidate.canonical_item_id}
                >
                  {`${candidate.name} (match ${candidate.score.toFixed(2)})`}
                </option>
              ))}
              {others.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.name}
                </option>
              ))}
              <option value={CREATE}>Create a new canonical item</option>
            </select>
          </label>
          {creating ? (
            <>
              <label className="grid gap-1 text-[11px] text-mut">
                Name
                <input
                  aria-label={`New item name for ${row.description}`}
                  className="w-56 border border-line bg-bg px-2 py-1 text-xs text-fg"
                  value={name}
                  onChange={(event) => {
                    setName(event.target.value);
                  }}
                  disabled={mutation.isPending}
                />
              </label>
              <label className="grid gap-1 text-[11px] text-mut">
                Base unit
                <input
                  aria-label={`Base unit for ${row.description}`}
                  className="w-20 border border-line bg-bg px-2 py-1 text-xs text-fg"
                  value={baseUnit}
                  onChange={(event) => {
                    setBaseUnit(event.target.value);
                  }}
                  disabled={mutation.isPending}
                />
              </label>
              {packInputs}
            </>
          ) : (
            <>
              <label className="grid gap-1 text-[11px] text-mut">
                Pack
                <select
                  aria-label={`Pack for ${row.description}`}
                  className="border border-line bg-bg px-2 py-1 text-xs text-fg"
                  value={pack}
                  onChange={(event) => {
                    setPackChoice(event.target.value);
                  }}
                  disabled={mutation.isPending}
                >
                  {(picked?.packs ?? []).map((option) => (
                    <option key={option.id} value={option.id}>
                      {packLabel(option, picked?.baseUnit ?? "")}
                    </option>
                  ))}
                  <option value={NO_PACK}>
                    {`No pack, priced per ${picked?.baseUnit ?? "base unit"}`}
                  </option>
                  <option value={NEW_PACK}>New pack</option>
                </select>
              </label>
              {pack === NEW_PACK ? packInputs : null}
            </>
          )}
          <button
            type="submit"
            className={buttonClass("need", "sm")}
            disabled={!canSubmit || mutation.isPending}
          >
            Map
          </button>
          {mutation.isError ? (
            <p role="alert" className="w-full text-xs text-bad">
              {errorTitle(mutation.error)}
            </p>
          ) : null}
        </form>
      </td>
    </tr>
  );
}

export function UnmappedItems({
  focusId,
}: {
  focusId?: string | undefined;
}): ReactElement | null {
  const unmapped = useQuery({
    queryKey: UNMAPPED_QUERY_KEY,
    queryFn: async (): Promise<Unmapped[]> => {
      const { data } = await apiClient.GET("/catalog-items/unmapped");
      return data ?? [];
    },
  });
  const options = useQuery({
    queryKey: ["items", "map-options"],
    enabled: (unmapped.data?.length ?? 0) > 0,
    queryFn: async (): Promise<ItemOption[]> => {
      const { data } = await apiClient.GET("/items", {
        params: { query: { limit: 200, offset: 0 } },
      });
      return (data?.items ?? []).map((item) => ({
        id: item.id,
        name: item.name,
        baseUnit: item.base_unit,
        packs: item.packs ?? [],
      }));
    },
  });
  const rows = unmapped.data ?? [];
  if (unmapped.isError && rows.length === 0)
    return (
      <ErrorState
        message="Couldn't check for supplier lines that need a match."
        onRetry={() => void unmapped.refetch()}
      />
    );
  if (rows.length === 0) return null;

  return (
    <section aria-labelledby="unmapped-heading" className="mt-6">
      <h2 id="unmapped-heading" className="text-sm font-semibold">
        Unmapped supplier items ({rows.length})
      </h2>
      <p className="mt-1 flex flex-wrap gap-x-2 text-xs text-mut">
        <StatusDot tone="need">Needs you</StatusDot>
        Match each line to one of your items, or create one. Nothing is
        compared until then.
      </p>
      <div className="mt-3 overflow-x-auto" tabIndex={0} aria-label="Unmapped">
        <table className="w-full border-collapse text-xs">
          <thead>
            <tr className="border-b border-line text-left text-mut">
              <th className="py-2 pr-4 font-normal">Supplier description</th>
              <th className="py-2 pr-4 font-normal">Supplier</th>
              <th className="py-2 pr-4 font-normal">SKU</th>
              <th className="py-2 font-normal">Match to</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <UnmappedRow
                key={row.id}
                row={row}
                items={options.data ?? []}
                focused={row.id === focusId}
              />
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}
