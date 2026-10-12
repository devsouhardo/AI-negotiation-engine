import { Link } from "@tanstack/react-router";
import type { ReactElement } from "react";

import type { components } from "@/api/types";
import { StatusDot, StepTrack } from "@/components/ui/status";
import type { StepState } from "@/components/ui/status";
import { formatDuration, useNow } from "@/components/ui/StepTimeline";

type Document = components["schemas"]["DocumentRead"];

// The pipeline stages in the order a file goes through them (app/jobs/pipeline.py).
const PIPELINE = ["parse", "sender_check", "classify", "embed", "extract"] as const;

// Past this a file still reading is called slow, in words, never in a warning color.
export const SLOW_MS = 5 * 60_000;

const STEP: Record<string, StepState> = {
  done: "done",
  completed: "done",
  success: "done",
  skipped: "skipped",
  running: "current",
  queued: "current",
  pending: "current",
  review: "need",
  failed: "failed",
  dead: "failed",
  error: "failed",
};

function statusOf(entry: unknown): string | undefined {
  if (typeof entry === "string") return entry;
  if (typeof entry === "object" && entry !== null && "status" in entry && typeof entry.status === "string") {
    return entry.status;
  }
  return undefined;
}

/** One StepTrack segment per pipeline stage, from `meta.pipeline[stage].status`. */
export function pipelineSteps(meta: Readonly<Record<string, unknown>>): StepState[] {
  const { pipeline } = meta;
  const stages = new Map<string, unknown>(
    typeof pipeline === "object" && pipeline !== null ? Object.entries(pipeline) : [],
  );
  return PIPELINE.map((stage) => {
    const status = statusOf(stages.get(stage));
    return (status === undefined ? undefined : STEP[status]) ?? "todo";
  });
}

/** Files APRON is reading now: name, how far along, and for how long. */
export function FilesWorking({
  documents,
  total,
}: {
  documents: readonly Document[];
  total: number;
}): ReactElement {
  const now = useNow(documents.length > 0);
  return (
    <section aria-labelledby="files-working-heading">
      <h2 id="files-working-heading" className="text-sm font-semibold">
        Files working <span className="font-normal text-dim">{total}</span>
      </h2>
      {documents.length === 0 ? (
        <p className="mt-2 text-xs text-mut">No files reading right now.</p>
      ) : (
        <ul className="mt-1">
          {documents.map((document) => {
            const elapsed = now - Date.parse(document.created_at);
            const name = document.display_name ?? document.filename ?? "Untitled file";
            return (
              <li key={document.id} className="border-b border-line py-2.5 text-xs animate-rise">
                <div className="flex items-center justify-between gap-3">
                  <Link
                    to="/documents"
                    search={{ highlight: document.id }}
                    className="min-w-0 truncate hover:underline"
                  >
                    {name}
                  </Link>
                  {elapsed > SLOW_MS ? (
                    <span className="shrink-0 font-mono text-dim tabular-nums">{`${formatDuration(elapsed)}, slow`}</span>
                  ) : (
                    <StatusDot tone="work" className="shrink-0 font-mono tabular-nums">
                      {formatDuration(elapsed)}
                    </StatusDot>
                  )}
                </div>
                <StepTrack steps={pipelineSteps(document.meta)} label={`${name}: reading`} className="mt-2 w-full" />
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
