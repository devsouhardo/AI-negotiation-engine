import { Link } from "@tanstack/react-router";
import type { ReactElement, ReactNode } from "react";

import type { components } from "@/api/types";
import { buttonClass } from "@/components/ui/button";
import { formatDuration } from "@/components/ui/StepTimeline";
import { formatMoney, formatNumber } from "@/lib/format";
import { formatTenantClock, formatTenantDateTime } from "@/lib/tenantTime";

import { RecordLink } from "./RecordLink";
import { denialText, jobLabel, mayState, runSubject, safetyCheck, toolLabel } from "./words";

type Run = components["schemas"]["RunOut"];
type ToolRule = components["schemas"]["ToolRuleOut"];

/** "0.4 s" and "1.4 s" under a minute (a run is often sub-second), the kit's "1:04" after. */
export function runSeconds(ms: number): string {
  if (ms >= 60_000) return formatDuration(ms);
  return `${(ms / 1000).toFixed(1).replace(/\.0$/u, "")} s`;
}

function lowerFirst(text: string): string {
  return text.charAt(0).toLowerCase() + text.slice(1);
}

const and = new Intl.ListFormat("en", { type: "conjunction" });
const or = new Intl.ListFormat("en", { type: "disjunction" });

type Step = { key: string; mark: "done" | "held"; label: string; detail?: string; time?: string; took?: string };

/** Each step in the order it started (the model call among the tools), then the check that stopped it if one did. */
function runSteps(run: Run, timezone: string | undefined): Step[] {
  const steps = run.steps.map((step, index): Step => {
    const timing = {
      time: formatTenantClock(step.started_at, timezone),
      ...(step.duration_ms === null ? {} : { took: runSeconds(step.duration_ms) }),
    };
    if (step.kind === "model") {
      const cost = step.cost_usd === null ? "cost not known" : formatMoney(step.cost_usd, "USD");
      return {
        key: `${index.toString()}-model`,
        mark: "done",
        label: `Asked the AI to ${lowerFirst(jobLabel(step.name))}`,
        detail: `${formatNumber((step.input_tokens ?? 0).toString())} tokens in, ${formatNumber((step.output_tokens ?? 0).toString())} out · ${cost}`,
        ...timing,
      };
    }
    return {
      key: `${index.toString()}-${step.name}`,
      mark: step.allowed ? "done" : "held",
      label: toolLabel(step.name),
      ...(step.allowed ? {} : { detail: denialText(step.reason) }),
      ...timing,
    };
  });
  if (run.status === "blocked") {
    steps.push({ key: "check", mark: "held", label: safetyCheck(run.block_code).step, detail: run.reason ?? "" });
  } else if (run.status === "error") {
    steps.push({ key: "error", mark: "held", label: "Stopped with an error", detail: run.reason ?? "" });
  }
  return steps;
}

/** What this run's job may use on its own (fixed in code), then what only a person can let it do. */
function couldUse(run: Run, rules: readonly ToolRule[] | undefined): string {
  const tools = run.allowed_tools.map((tool) => lowerFirst(toolLabel(tool)));
  const after = (rules ?? []).filter((rule) => mayState(rule) === "after_approval").map((rule) => lowerFirst(toolLabel(rule.tool)));
  const never = (rules ?? []).filter((rule) => mayState(rule) === "never").map((rule) => lowerFirst(toolLabel(rule.tool)));
  const own = and.format(tools);
  return [
    tools.length === 0 ? "It may use no tools." : `${own.charAt(0).toUpperCase()}${own.slice(1)}.`,
    after.length === 0 ? "" : `It can ${and.format(after)} only after a person approves.`,
    never.length === 0 ? "" : `It can never ${or.format(never)}.`,
  ]
    .filter((sentence) => sentence !== "")
    .join(" ");
}

export type RunDetailProps = {
  run: Run;
  /** The permission list; undefined until it loads. */
  rules: readonly ToolRule[] | undefined;
  timezone: string | undefined;
};

/**
 * One AI run: the job and what it worked on, and for a blocked run which safety check
 * held it and the button a person needs. Every step with its start and how long it took,
 * the model step's tokens and cost, and what the job may use from the registry in code.
 */
export function RunDetail({ run, rules, timezone }: RunDetailProps): ReactElement {
  const held = run.status === "blocked" || run.status === "error";
  const subject = run.subject_type !== null && run.subject_id !== null ? { type: run.subject_type, id: run.subject_id } : null;
  return (
    <article aria-labelledby={`run-${run.id}`} data-testid="run-detail" className="animate-fade px-5 py-4">
      <p className="text-[11px] text-dim">Runs · {formatTenantDateTime(run.created_at, timezone)}</p>
      <h2 id={`run-${run.id}`} className="mt-1 text-base font-semibold">
        {jobLabel(run.kind)}
      </h2>
      <p className="mt-0.5 text-xs text-mut">{runSubject(run)}</p>

      {held ? (
        <div
          role="note"
          className="mt-2.5 flex flex-wrap items-center justify-between gap-2.5 border-l-2 border-bad bg-[#0e0606] px-2.5 py-[7px] text-xs text-mut"
        >
          <p className="min-w-0 flex-1">
            <b className="font-medium text-fg">{run.status === "blocked" ? "Blocked by a safety check." : "Failed."}</b>{" "}
            {run.reason}
          </p>
          {run.status === "blocked" && run.subject_link !== null ? (
            <RecordLink link={run.subject_link} className={buttonClass("secondary", "sm")}>
              {safetyCheck(run.block_code).action}
            </RecordLink>
          ) : null}
        </div>
      ) : null}

      <ol aria-label="Steps" className="mt-3 grid">
        {runSteps(run, timezone).map((step, index, steps) => (
          <StepRow key={step.key} step={step} last={index === steps.length - 1} />
        ))}
      </ol>

      <div className="mt-1.5 flex flex-wrap justify-between gap-2 border-t border-[#1a1a1a] pt-2 text-[11px] text-dim">
        <span>
          {runSeconds(run.steps.reduce((total, step) => total + (step.duration_ms ?? 0), 0))} in all · {run.cost_usd === null ? "cost not known" : formatMoney(run.cost_usd, "USD")}
        </span>
        {subject === null ? null : (
          <Link
            to="/activity"
            search={{ tab: "audit", entity_type: subject.type, entity_id: subject.id }}
            className="text-mut underline decoration-[#555] underline-offset-2 hover:text-fg"
          >
            These steps in the audit log
          </Link>
        )}
      </div>

      <section aria-labelledby={`run-${run.id}-tools`} className="mt-[18px]">
        <h3
          id={`run-${run.id}-tools`}
          className="flex items-baseline justify-between border-b border-line pb-1.5 text-[12.5px] font-semibold"
        >
          What it could use
          <span className="text-[11px] font-normal text-dim">fixed in code</span>
        </h3>
        <p className="mt-1.5 text-xs text-mut">{couldUse(run, rules)}</p>
      </section>
    </article>
  );
}

const MARK: Record<Step["mark"], ReactNode> = { done: "✓", held: "!" };
const MARK_CLASS: Record<Step["mark"], string> = {
  done: "border-[#3a3a3a] text-ok",
  held: "border-[#5a2a2a] text-bad",
};

function StepRow({ step, last }: { step: Step; last: boolean }): ReactElement {
  return (
    <li data-mark={step.mark} className="relative grid grid-cols-[22px_minmax(0,1fr)_64px_40px] items-start gap-x-2.5 py-1.5 text-xs">
      {last ? null : <span aria-hidden="true" className="absolute bottom-[-7px] left-[10px] top-[27px] w-px bg-[#262626]" />}
      <span
        aria-hidden="true"
        className={`z-10 grid size-[21px] place-items-center rounded-full border-[1.5px] bg-bg text-[10px] ${MARK_CLASS[step.mark]}`}
      >
        {MARK[step.mark]}
      </span>
      <div className="min-w-0">
        {step.mark === "held" ? <span className="sr-only">Held: </span> : null}
        {step.label}
        {step.detail ? <small className="block text-[11px] text-dim">{step.detail}</small> : null}
      </div>
      <span className="pt-0.5 font-mono text-[10.5px] text-dim">{step.time ?? ""}</span>
      <span className="pt-px text-right font-mono text-[11px] text-mut">{step.took ?? ""}</span>
    </li>
  );
}
