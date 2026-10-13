import { Link } from "@tanstack/react-router";
import type { ReactElement } from "react";

import { buttonClass } from "@/components/ui/button";

import { STAGES } from "./deals";
import type { DealStage } from "./deals";

// What fills each later stage, so an empty tenant reads a path instead of empty tables.
const UNLOCKS: Record<Exclude<DealStage, "bring_in">, string> = {
  check: "Fills when APRON finds something it won't guess about.",
  find: "Unlocks with 2 quotes for one item, or a PO history as baseline.",
  negotiate: "Starts from an opportunity you choose.",
  approve: "High-impact actions wait here for a named person.",
  prove: "Agreed prices show as realized once invoices match.",
};

/** A tenant with no documents yet: stage 1 lit with its action, the rest dimmed with what unlocks them. */
export function FirstDay(): ReactElement {
  return (
    <section aria-labelledby="first-day-heading" className="animate-fade">
      <h2 id="first-day-heading" className="text-sm font-semibold">
        Your first deal starts with a document
      </h2>
      <ol className="mt-3 grid gap-px overflow-hidden rounded-lg border border-line bg-line sm:grid-cols-2 lg:grid-cols-6">
        {STAGES.map(({ stage, label }, index) => (
          <li
            key={stage}
            aria-current={stage === "bring_in" ? "step" : undefined}
            className={`bg-bg p-3 text-xs ${stage === "bring_in" ? "" : "text-dim"}`}
          >
            <p className="flex items-center gap-2 font-medium">
              <span
                aria-hidden="true"
                className={`grid size-5 place-items-center rounded-full border text-[10px] ${stage === "bring_in" ? "border-fg text-fg" : "border-line"}`}
              >
                {index + 1}
              </span>
              <span className={stage === "bring_in" ? "text-fg" : ""}>{label}</span>
            </p>
            {stage === "bring_in" ? (
              <>
                <p className="mt-2 text-sm font-semibold text-fg">Start here</p>
                <p className="mt-1 text-mut">
                  Upload a quote, a PO export or your item list, or forward supplier emails.
                </p>
                <Link to="/documents/upload" className={`mt-3 ${buttonClass("primary", "sm")}`}>
                  Add documents
                </Link>
              </>
            ) : (
              <p className="mt-2">{UNLOCKS[stage]}</p>
            )}
          </li>
        ))}
      </ol>
    </section>
  );
}
