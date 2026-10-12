import { useEffect, useState } from "react";
import type { ReactElement, ReactNode } from "react";

import { formatTenantClock } from "@/lib/tenantTime";

import type { StepState } from "./status";

export type TimelineStep = {
  key: string;
  label: string;
  detail?: ReactNode;
  state: StepState;
  startedAt?: string | null;
  finishedAt?: string | null;
};

/** "3 s" under a minute, "0:41" or "6:02" after, "1:04:09" past an hour. */
export function formatDuration(ms: number): string {
  const total = Math.max(0, Math.floor(ms / 1000));
  if (total < 60) return `${total.toString()} s`;
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const seconds = (total % 60).toString().padStart(2, "0");
  return hours > 0
    ? `${hours.toString()}:${minutes.toString().padStart(2, "0")}:${seconds}`
    : `${minutes.toString()}:${seconds}`;
}

function stepDuration(step: TimelineStep, now: number): number | null {
  if (!step.startedAt) return null;
  const start = Date.parse(step.startedAt);
  if (Number.isNaN(start)) return null;
  const end = step.finishedAt ? Date.parse(step.finishedAt) : step.state === "current" ? now : NaN;
  return Number.isNaN(end) ? null : end - start;
}

/** Current time, refreshed once a second only while `live`; a text tick, never an animation. */
export function useNow(live: boolean): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!live) return;
    const timer = setInterval(() => {
      setNow(Date.now());
    }, 1000);
    return () => {
      clearInterval(timer);
    };
  }, [live]);
  return now;
}

const MARK: Record<StepState, string> = {
  done: "✓",
  current: "●",
  need: "!",
  failed: "×",
  skipped: "·",
  todo: "",
};

const MARK_CLASS: Record<StepState, string> = {
  done: "border-[#3f3f3f] text-ok",
  current: "border-work text-work shadow-[0_0_0_3px_rgba(56,189,248,0.14)]",
  need: "border-need text-need",
  failed: "border-bad text-bad",
  skipped: "border-line text-dim",
  todo: "border-line",
};

/**
 * Every step of a piece of work with its start time and duration. A running step's
 * elapsed time ticks once a second; nothing else moves.
 */
export function StepTimeline({
  steps,
  timezone,
  label,
}: {
  steps: readonly TimelineStep[];
  timezone: string | undefined;
  label: string;
}): ReactElement {
  const now = useNow(steps.some((step) => step.state === "current"));
  return (
    <ol aria-label={label} className="grid">
      {steps.map((step, index) => {
        const duration = stepDuration(step, now);
        const last = index === steps.length - 1;
        return (
          <li
            key={step.key}
            data-state={step.state}
            className="relative grid grid-cols-[22px_1fr_auto_3rem] items-start gap-x-2.5 py-1.5"
          >
            {last ? null : (
              <span aria-hidden="true" className="absolute bottom-[-6px] left-[10px] top-7 w-px bg-line" />
            )}
            <span
              aria-hidden="true"
              className={`z-10 grid size-[21px] place-items-center rounded-full border-[1.5px] bg-bg text-[10px] ${MARK_CLASS[step.state]}`}
            >
              {MARK[step.state]}
            </span>
            <div className={step.state === "todo" || step.state === "skipped" ? "text-dim" : ""}>
              {step.label}
              {step.detail ? <p className="text-[11px] text-dim">{step.detail}</p> : null}
            </div>
            <span className="pt-0.5 font-mono text-[10.5px] text-dim">
              {step.startedAt ? formatTenantClock(step.startedAt, timezone) : step.state === "todo" ? "next" : ""}
            </span>
            <span
              className={`pt-px text-right font-mono text-[11px] ${step.state === "current" ? "text-work" : "text-mut"}`}
            >
              {duration === null ? "" : formatDuration(duration)}
            </span>
          </li>
        );
      })}
    </ol>
  );
}
