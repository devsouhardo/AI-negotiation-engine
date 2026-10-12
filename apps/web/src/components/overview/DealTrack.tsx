import type { ReactElement } from "react";

import { STAGES, trackNodes } from "./deals";
import type { DealStage, DealTone } from "./deals";

// The current node: ringed by who moves it next, filled green once done.
const CURRENT: Record<DealTone, string> = {
  need: "size-3.5 border-2 border-need bg-bg",
  work: "size-3.5 border-2 border-work bg-bg",
  wait: "size-3.5 border-2 border-fg bg-bg",
  ok: "size-3 bg-ok",
};

/** Six nodes, one per stage, joined by a line; `label` says in words what the colors show. */
export function DealTrack({
  stage,
  tone,
  label,
}: {
  stage: DealStage;
  tone: DealTone;
  label: string;
}): ReactElement {
  const nodes = trackNodes(stage);
  return (
    <div role="img" aria-label={label} className="grid grid-cols-6">
      {nodes.map((node, index) => (
        <span
          // Stages are positional and never reorder.
          key={STAGES[index]?.stage ?? index}
          data-node={node}
          className="relative flex h-5 items-center justify-center"
        >
          {index > 0 ? (
            <span
              aria-hidden="true"
              className={`absolute top-1/2 left-0 h-px w-1/2 ${node === "todo" ? "bg-line" : "bg-[#8d8d8d]"}`}
            />
          ) : null}
          {index < nodes.length - 1 ? (
            <span
              aria-hidden="true"
              className={`absolute top-1/2 right-0 h-px w-1/2 ${node === "done" ? "bg-[#8d8d8d]" : "bg-line"}`}
            />
          ) : null}
          <span
            aria-hidden="true"
            className={`relative rounded-full transition-colors duration-200 ${
              node === "done"
                ? "size-3 bg-[#8d8d8d]"
                : node === "current"
                  ? CURRENT[tone]
                  : "size-3 border border-[#3a3a3a] bg-bg"
            }`}
          />
        </span>
      ))}
    </div>
  );
}
