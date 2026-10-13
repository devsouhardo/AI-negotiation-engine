import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { ReactElement } from "react";
import { useState } from "react";

import { isApiError } from "@/api/client";
import type { components } from "@/api/types";
import { validUnits } from "@/components/PackList";
import { buttonClass } from "@/components/ui/button";
import { apiClient } from "@/lib/apiClient";
import { formatNumber } from "@/lib/format";
import { splitSummary } from "@/lib/reviewKinds";

type ReviewItem = components["schemas"]["ReviewItemOut"];
type LinkItem = components["schemas"]["LinkItemAction"];
type Pack = components["schemas"]["ItemPackOut"];
type Option = { id: string; name: string; unit: string; packs: Pack[] };
type Candidate = { id: string; name: string; score: number };

const OTHER = "__other__";
const NEW = "__new__";
const NO_PACK = "";
const NEW_PACK = "__new_pack__";

const CONTROL =
  "rounded-md border border-line bg-bg px-2 py-1 text-xs text-fg placeholder:text-dim focus:border-fg focus:outline-none disabled:opacity-40";

/** The matcher's proposals from the question's payload; anything malformed is left out. */
function candidates(payload: ReviewItem["payload"]): Candidate[] {
  const raw = payload?.candidates;
  if (!Array.isArray(raw)) return [];
  return raw.flatMap((entry: unknown) =>
    typeof entry === "object" &&
    entry !== null &&
    "canonical_item_id" in entry &&
    typeof entry.canonical_item_id === "string" &&
    "name" in entry &&
    typeof entry.name === "string"
      ? [{ id: entry.canonical_item_id, name: entry.name, score: "score" in entry ? Number(entry.score) : Number.NaN }]
      : [],
  );
}

function packLabel(pack: Pack, unit: string): string {
  return pack.confirmed ? `${pack.pack_name} (${formatNumber(pack.units_per_pack)} ${unit})` : `${pack.pack_name} (unconfirmed)`;
}

/** An item's only confirmed pack is the likely one; the person sees it and can change it. */
function defaultPack(option: Option | undefined): string {
  const confirmed = option?.packs.filter((pack) => pack.confirmed) ?? [];
  return confirmed.length === 1 && confirmed[0] !== undefined ? confirmed[0].id : NO_PACK;
}

/** A labelled text input; the label is its accessible name and the placeholder shows what goes in. */
function Field({
  label,
  placeholder,
  width,
  value,
  onChange,
  disabled,
  decimal = false,
}: {
  label: string;
  placeholder: string;
  width: "w-20" | "w-32" | "w-56";
  value: string;
  onChange: (value: string) => void;
  disabled: boolean;
  /** A number field: phones show the decimal keypad. */
  decimal?: boolean;
}): ReactElement {
  return (
    <input
      aria-label={label}
      inputMode={decimal ? "decimal" : undefined}
      placeholder={placeholder}
      className={`${CONTROL} ${width}`}
      value={value}
      disabled={disabled}
      onChange={(event) => {
        onChange(event.target.value);
      }}
    />
  );
}

function errorTitle(error: unknown): string {
  if (isApiError(error)) return error.title;
  return error instanceof Error && error.message !== "" ? error.message : "no answer from the server";
}

export type ItemMatchAnswerProps = {
  item: ReviewItem;
  onResolve: (payload: LinkItem) => void;
  disabled: boolean;
};

/**
 * "Which of your items is this?": the matcher's candidates, another of your items, or a
 * new one, with the supplier's pack (one of the item's packs, none, or one typed here).
 * Same item answers the question (link_item); Not this drops a candidate and keeps it open.
 * Field labels never say "Units per pack": that names the pack question's field.
 */
export function ItemMatchAnswer({ item, onResolve, disabled }: ItemMatchAnswerProps): ReactElement {
  const queryClient = useQueryClient();
  const proposed = candidates(item.payload);
  const line = splitSummary(item.subject_summary).head ?? "";
  const options = useQuery({
    queryKey: ["items", "match-options"],
    queryFn: async (): Promise<Option[]> => {
      const { data } = await apiClient.GET("/items", { params: { query: { limit: 200, offset: 0 } } });
      return (data?.items ?? []).map((option) => ({
        id: option.id,
        name: option.name,
        unit: option.base_unit,
        packs: option.packs ?? [],
      }));
    },
  });
  const notThis = useMutation({
    mutationFn: async (candidate: Candidate): Promise<void> => {
      await apiClient.POST("/catalog-items/{catalog_item_id}/reject-candidate", {
        params: { path: { catalog_item_id: item.subject_id } },
        body: { canonical_item_id: candidate.id },
      });
    },
    onSettled: async () => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["review"] }),
        queryClient.invalidateQueries({ queryKey: ["catalog-items"] }),
      ]);
    },
  });

  const [choice, setChoice] = useState<string>(proposed[0]?.id ?? OTHER);
  const [otherId, setOtherId] = useState("");
  // null follows the chosen item's default pack, which arrives with the item list.
  const [packChoice, setPackChoice] = useState<string | null>(null);
  const [packName, setPackName] = useState("");
  const [units, setUnits] = useState("");
  const [name, setName] = useState(line);
  const [baseUnit, setBaseUnit] = useState("each");

  const creating = choice === NEW;
  const targetId = choice === OTHER ? otherId : creating ? "" : choice;
  const target = options.data?.find((option) => option.id === targetId);
  const targetName = target?.name ?? proposed.find((candidate) => candidate.id === targetId)?.name ?? "";
  const pack = packChoice ?? defaultPack(target);
  const typedPack = creating || pack === NEW_PACK;
  const unitsValid = units.trim() === "" ? !(pack === NEW_PACK && !creating) : validUnits(units.trim());
  const ready = creating
    ? name.trim() !== "" && baseUnit.trim() !== "" && unitsValid && (units.trim() === "" || packName.trim() !== "")
    : targetId !== "" && (pack !== NEW_PACK || (packName.trim() !== "" && unitsValid));

  function choose(next: string): void {
    setChoice(next);
    setPackChoice(null);
  }

  function submit(): void {
    if (!ready) return;
    if (creating) {
      const create: NonNullable<LinkItem["create_item"]> = { name: name.trim(), base_unit: baseUnit.trim() };
      if (packName.trim() !== "") create.pack_name = packName.trim();
      if (units.trim() !== "") create.units_per_pack = units.trim();
      onResolve({ action: "link_item", create_item: create });
      return;
    }
    const answer: LinkItem = { action: "link_item", canonical_item_id: targetId };
    if (pack === NEW_PACK) answer.new_pack = { pack_name: packName.trim(), units_per_pack: units.trim() };
    else if (pack !== NO_PACK) answer.item_pack_id = pack;
    onResolve(answer);
  }

  const radio = (value: string, label: ReactElement | string): ReactElement => (
    <label className="inline-flex items-center gap-2 text-xs">
      <input
        type="radio"
        name={`match-${item.id}`}
        className="accent-[var(--color-need)]"
        checked={choice === value}
        disabled={disabled}
        onChange={() => {
          choose(value);
        }}
      />
      {label}
    </label>
  );

  return (
    <form
      aria-label="Which of your items is this"
      className="grid w-full gap-3"
      onSubmit={(event) => {
        event.preventDefault();
        submit();
      }}
    >
      <fieldset className="grid gap-1.5">
        <legend className="mb-1 text-[10.5px] text-dim">Your item</legend>
        {proposed.map((candidate) => (
          <div key={candidate.id} className="flex flex-wrap items-center gap-2">
            {radio(
              candidate.id,
              <>
                {candidate.name}
                {Number.isFinite(candidate.score) ? (
                  <span className="font-mono text-[10.5px] text-dim">match {candidate.score.toFixed(2)}</span>
                ) : null}
              </>,
            )}
            <button
              type="button"
              aria-label={`Not this: ${candidate.name}`}
              className={buttonClass("ghost", "sm")}
              disabled={disabled || notThis.isPending}
              onClick={() => {
                notThis.mutate(candidate);
                if (choice === candidate.id) choose(OTHER);
              }}
            >
              Not this
            </button>
          </div>
        ))}
        <div className="flex flex-wrap items-center gap-2">
          {radio(OTHER, "Another of your items")}
          {choice === OTHER ? (
            <select
              aria-label="Which item"
              className={`${CONTROL} min-w-48`}
              value={otherId}
              disabled={disabled || options.isPending}
              onChange={(event) => {
                setOtherId(event.target.value);
                setPackChoice(null);
              }}
            >
              <option value="">Choose an item</option>
              {(options.data ?? []).map((option) => (
                <option key={option.id} value={option.id}>
                  {option.name}
                </option>
              ))}
            </select>
          ) : null}
        </div>
        {radio(NEW, "A new item")}
      </fieldset>
      {notThis.isError ? <p className="text-[11.5px] text-bad">Not saved: {errorTitle(notThis.error)}</p> : null}

      <div className="flex flex-wrap items-center gap-2">
        {creating ? (
          <>
            <Field label="New item name" placeholder="Name" width="w-56" value={name} onChange={setName} disabled={disabled} />
            <Field label="Base unit" placeholder="each" width="w-20" value={baseUnit} onChange={setBaseUnit} disabled={disabled} />
          </>
        ) : targetId === "" ? null : (
          <label className="inline-flex items-center gap-1.5 text-[11px] text-dim">
            Supplier&apos;s pack
            <select
              aria-label="Supplier's pack"
              className={CONTROL}
              value={pack}
              disabled={disabled}
              onChange={(event) => {
                setPackChoice(event.target.value);
              }}
            >
              {(target?.packs ?? []).map((option) => (
                <option key={option.id} value={option.id}>
                  {packLabel(option, target?.unit ?? "")}
                </option>
              ))}
              <option value={NO_PACK}>{`No pack, priced per ${target?.unit ?? "base unit"}`}</option>
              <option value={NEW_PACK}>New pack</option>
            </select>
          </label>
        )}
        {typedPack && (creating || targetId !== "") ? (
          <>
            <Field
              label="New pack name"
              placeholder={creating ? "Pack (optional)" : "Pack name"}
              width="w-32"
              value={packName}
              onChange={setPackName}
              disabled={disabled}
            />
            <Field
              label="Units in one pack"
              placeholder="Units"
              width="w-20"
              value={units}
              onChange={setUnits}
              disabled={disabled}
              decimal
            />
          </>
        ) : null}
        <button type="submit" className={buttonClass("primary", "sm")} disabled={disabled || !ready}>
          {creating ? `Create ${name.trim() === "" ? "the item" : name.trim()} and match` : `Same item${targetName === "" ? "" : `: ${targetName}`}`}
        </button>
      </div>
    </form>
  );
}
