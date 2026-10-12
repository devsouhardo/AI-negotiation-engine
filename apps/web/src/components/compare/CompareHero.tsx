import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";
import { useId, useState, type ReactElement } from "react";

import { isApiError } from "@/api/client";
import type { components } from "@/api/types";
import { buttonClass } from "@/components/ui/button";
import { ErrorState } from "@/components/ui/states";
import { apiClient } from "@/lib/apiClient";
import { formatMoney, formatNumber, formatPrice } from "@/lib/format";

import { InputsTable } from "./InputsTable";
import { Steps } from "./CompareTable";
import { deltaWords, noBestWords } from "./words";

type Comparison = components["schemas"]["Comparison"];
type CompareRow = components["schemas"]["CompareRow"];
type Opportunity = components["schemas"]["OpportunityOut"];

// Same key and shape as /opportunities with "All statuses", so both share one cache entry.
const ALL_OPPORTUNITIES = { limit: 200, offset: 0 };

function errorTitle(error: unknown): string {
  if (isApiError(error)) return error.title;
  if (error instanceof Error && error.message.trim() !== "")
    return error.message;
  return "The negotiation could not be started";
}

/**
 * Start negotiation, as on /opportunities: the open, verified cheaper-quote opportunity
 * for this item and supplier. Any other state of it links to the opportunity instead.
 */
function NegotiateAction({
  itemId,
  best,
}: {
  itemId: string;
  best: CompareRow;
}): ReactElement {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const opportunities = useQuery({
    queryKey: ["opportunities", ALL_OPPORTUNITIES],
    queryFn: async (): Promise<Opportunity[]> => {
      const { data } = await apiClient.GET("/opportunities", {
        params: { query: ALL_OPPORTUNITIES },
      });
      return data?.items ?? [];
    },
  });
  const start = useMutation({
    mutationFn: async (opportunityId: string): Promise<void> => {
      const { data } = await apiClient.POST(
        "/opportunities/{opportunity_id}/negotiate",
        { params: { path: { opportunity_id: opportunityId } } },
      );
      if (data === undefined)
        throw new Error("The API returned no negotiation");
      // In-place navigation keeps the cache, so refresh what starting a negotiation changed.
      for (const queryKey of [["opportunities"], ["opportunity"], ["negotiations"], ["home"]]) {
        void queryClient.invalidateQueries({ queryKey });
      }
      await navigate({ to: "/negotiations/$id", params: { id: data.id } });
    },
  });
  const opportunity = opportunities.data?.find(
    (candidate) =>
      candidate.kind === "cheaper_quote" &&
      candidate.status !== "dismissed" &&
      candidate.item?.id === itemId &&
      candidate.supplier.id === best.supplier.id,
  );

  if (
    opportunity !== undefined &&
    (opportunity.status !== "open" || opportunity.confidence !== "verified")
  ) {
    return (
      <Link
        className={buttonClass("primary")}
        to="/opportunities"
        search={{ id: opportunity.id }}
      >
        Open opportunity
      </Link>
    );
  }
  const blocked =
    opportunity === undefined
      ? opportunities.isPending
        ? null
        : "APRON has not opened an opportunity for this switch yet."
      : opportunity.can_negotiate
        ? null
        : (opportunity.negotiate_block_reason ??
          "Supplier is not eligible for negotiation.");
  return (
    <div className="grid justify-items-end gap-1">
      <button
        type="button"
        className={buttonClass("primary")}
        disabled={
          opportunity === undefined || blocked !== null || start.isPending
        }
        onClick={() => {
          if (opportunity !== undefined) start.mutate(opportunity.id);
        }}
      >
        Start negotiation
      </button>
      {blocked === null ? null : (
        <p className="max-w-56 text-right text-[11px] text-mut">{blocked}</p>
      )}
      {start.isError ? <ErrorState message={errorTitle(start.error)} /> : null}
    </div>
  );
}

/** What "Why this number" opens: the saving's arithmetic as the API states it, then every input. */
function WhyPanel({
  id,
  open,
  comparison,
  baseUnit,
}: {
  id: string;
  open: boolean;
  comparison: Comparison;
  baseUnit: string;
}): ReactElement {
  const { best, baseline } = comparison;
  const landed = best?.normalized?.landed_unit_price ?? null;
  return (
    // Hidden, not unmounted: the inputs stay in the page for find-in-page and tests.
    <div id={id} hidden={!open} className="mt-3 animate-fade text-xs">
      {best !== null && baseline !== null ? (
        <div className="grid gap-2">
          <Steps
            row={best}
            currency={comparison.currency}
            baseUnit={baseUnit}
          />
          <p className="font-mono text-[11px] text-mut">
            ({formatPrice(baseline.price)} baseline - {formatPrice(landed)}{" "}
            landed) x {formatNumber(comparison.annual_volume)} {baseUnit} a year
            = {formatMoney(comparison.savings_per_year, comparison.currency)} a
            year
          </p>
          {best.assumptions.map((assumption) => (
            <p key={assumption.code} className="text-mut">
              Assumes: {assumption.detail}
            </p>
          ))}
        </div>
      ) : null}
      <h2 className="mt-4 text-[11px] font-medium text-dim">
        What each quote said
      </h2>
      <div className="mt-1">
        <InputsTable inputs={comparison.inputs} />
      </div>
    </div>
  );
}

/** The answer first: the best switch, its landed price and yearly saving, or why there is none. */
export function CompareHero({
  comparison,
  baseUnit,
  itemId,
}: {
  comparison: Comparison;
  baseUnit: string;
  itemId: string;
}): ReactElement {
  const [open, setOpen] = useState(false);
  const panelId = useId();
  const best = comparison.best;
  const landed = best?.normalized?.landed_unit_price ?? null;
  const why = (
    <button
      type="button"
      className={buttonClass("secondary")}
      aria-expanded={open}
      aria-controls={panelId}
      onClick={() => {
        setOpen((value) => !value);
      }}
    >
      {best === null ? "Show the inputs" : "Why this number"}
    </button>
  );

  return (
    <>
      <section
        aria-label="Answer"
        data-testid="compare-hero"
        className="mt-4 flex animate-fade flex-wrap items-center justify-between gap-x-5 gap-y-3 rounded-[10px] border border-line px-4 py-3.5"
      >
        {best === null || landed === null ? (
          <>
            <div className="min-w-0 flex-1">
              <p className="text-[11.5px] text-mut">No switch yet</p>
              <p className="mt-0.5 text-sm">
                {noBestWords(comparison, baseUnit)}
              </p>
            </div>
            {why}
          </>
        ) : (
          <>
            <div className="min-w-0 flex-1">
              <p className="text-[11.5px] text-mut">Best switch</p>
              <p className="mt-0.5 text-sm">
                {best.supplier.name} at{" "}
                <span className="font-mono">
                  {formatPrice(landed)}/{baseUnit}
                </span>{" "}
                landed, {deltaWords(best.delta_pct)}
              </p>
            </div>
            <div className="text-right">
              <p
                className="font-mono text-[22px] font-semibold tracking-tight text-ok"
                data-testid="hero-saving"
              >
                {formatMoney(comparison.savings_per_year)}
              </p>
              <p className="text-[11px] text-dim">
                {comparison.currency}/yr
                {best.confidence === null ? "" : ` · ${best.confidence}`} · no
                model produced this number
              </p>
            </div>
            <div className="flex flex-wrap items-start gap-2">
              <NegotiateAction itemId={itemId} best={best} />
              {why}
            </div>
          </>
        )}
      </section>
      <WhyPanel
        id={panelId}
        open={open}
        comparison={comparison}
        baseUnit={baseUnit}
      />
    </>
  );
}
