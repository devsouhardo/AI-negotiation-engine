import type { ReactElement } from "react";

type JsonRecord = Record<string, unknown>;

type Stage = {
  name: string;
  status: string | undefined;
};

function isRecord(value: unknown): value is JsonRecord {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function stringValue(value: unknown): string | undefined {
  return typeof value === "string" && value.trim() !== "" ? value : undefined;
}

function stageList(value: unknown): Stage[] {
  if (Array.isArray(value)) {
    return value.flatMap((entry, index): Stage[] => {
      if (typeof entry === "string" && entry.trim() !== "") {
        return [{ name: entry, status: undefined }];
      }
      if (!isRecord(entry)) return [];
      const name =
        stringValue(entry.stage) ??
        stringValue(entry.name) ??
        `stage-${String(index + 1)}`;
      return [{ name, status: stringValue(entry.status) }];
    });
  }

  if (!isRecord(value)) return [];
  // JSONB orders object keys by length then bytes, so the stored key order
  // says nothing about the pipeline: render a fixed order instead (#604).
  const known = new Set<string>(PIPELINE_ORDER);
  const names = [
    ...PIPELINE_ORDER.filter((name) => name in value),
    ...Object.keys(value).filter((name) => !known.has(name)),
  ];
  return names.map((name): Stage => {
    const details = value[name];
    if (typeof details === "string") return { name, status: details };
    if (!isRecord(details)) return { name, status: undefined };
    return { name, status: stringValue(details.status) };
  });
}

const PIPELINE_ORDER: readonly string[] = [
  "parse",
  "sender_check",
  "classify",
  "embed",
  "extract",
];

function label(value: string): string {
  return value
    .replaceAll("_", " ")
    .replaceAll("-", " ")
    .replace(/\b\w/g, (character) => character.toUpperCase());
}

function statusClass(status: string | undefined): string {
  if (status === "done" || status === "completed" || status === "success") {
    return "text-ok";
  }
  if (status === "running" || status === "queued" || status === "pending") {
    return "text-work";
  }
  if (status === "review") return "text-need";
  if (status === "failed" || status === "dead" || status === "error") {
    return "text-bad";
  }
  return "text-mut";
}

export type PipelineStagesProps = {
  meta: Readonly<Record<string, unknown>>;
};

export function PipelineStages({
  meta,
}: PipelineStagesProps): ReactElement | null {
  const stages = stageList(meta.pipeline);
  if (stages.length === 0) return null;

  return (
    <div aria-label="Pipeline stages" className="mt-1 flex flex-wrap gap-1">
      {stages.map((stage) => (
        <span
          key={`${stage.name}-${stage.status ?? "unknown"}`}
          className={`border border-line px-1 py-0.5 text-[10px] ${statusClass(stage.status)}`}
          title={
            stage.status === undefined
              ? undefined
              : `${label(stage.name)}: ${stage.status}`
          }
        >
          {label(stage.name)}
        </span>
      ))}
    </div>
  );
}
