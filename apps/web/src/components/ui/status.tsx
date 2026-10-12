import type { ReactElement, ReactNode } from "react";

/** What a status color means; see the tokens in styles.css. */
export type Tone = "work" | "idle" | "need" | "bad" | "ok";

const TONE_TEXT: Record<Tone, string> = {
  work: "text-work",
  idle: "text-idle",
  need: "text-need",
  bad: "text-bad",
  ok: "text-ok",
};

const TONE_BG: Record<Tone, string> = {
  work: "bg-work",
  idle: "bg-idle",
  need: "bg-need",
  bad: "bg-bad",
  ok: "bg-ok",
};

/** A colored dot and its label, e.g. "● Reading prices". The text says the status; color only reinforces it. */
export function StatusDot({
  tone,
  children,
  className = "",
}: {
  tone: Tone;
  children: ReactNode;
  className?: string;
}): ReactElement {
  return (
    <span
      data-tone={tone}
      className={`inline-flex items-center gap-1.5 font-medium ${TONE_TEXT[tone]} ${className}`}
    >
      <span aria-hidden="true" className={`size-[7px] shrink-0 rounded-full ${TONE_BG[tone]}`} />
      {children}
    </span>
  );
}

/** A determinate bar; the width eases to each new value and never animates on its own. */
export function ProgressBar({
  value,
  max,
  label,
  tone = "work",
  className = "w-full",
}: {
  value: number;
  max: number;
  label: string;
  tone?: Tone;
  className?: string;
}): ReactElement {
  const percent = max > 0 ? Math.min(100, Math.max(0, (value / max) * 100)) : 0;
  return (
    <div
      role="progressbar"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={max}
      aria-valuenow={value}
      className={`h-1 overflow-hidden rounded-full bg-sur2 ${className}`}
    >
      <div
        className={`h-full rounded-full transition-[width] duration-300 ease-soft ${TONE_BG[tone]}`}
        style={{ width: `${percent.toString()}%` }}
      />
    </div>
  );
}

export type StepState = "done" | "current" | "need" | "failed" | "skipped" | "todo";

const STEP_CLASS: Record<StepState, string> = {
  done: "bg-[#8d8d8d]",
  current: "bg-work",
  need: "bg-need",
  failed: "bg-bad",
  skipped: "bg-[repeating-linear-gradient(90deg,#3a3a3a_0_3px,transparent_3px_6px)]",
  todo: "bg-sur2",
};

/** Compact segmented progress, one segment per pipeline step. */
export function StepTrack({
  steps,
  label,
  className = "w-48",
}: {
  steps: readonly StepState[];
  label: string;
  className?: string;
}): ReactElement {
  return (
    <div role="img" aria-label={label} className={`flex gap-[3px] ${className}`}>
      {steps.map((state, index) => (
        <span
          // Steps are positional and never reorder.
          key={index}
          data-state={state}
          className={`h-1 flex-1 rounded-full transition-colors duration-200 ${STEP_CLASS[state]}`}
        />
      ))}
    </div>
  );
}
