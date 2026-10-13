/**
 * Pure mappings for the documents inbox (#773): which files fit a chosen type, where a
 * document stands (its group), its pipeline steps from `meta.pipeline`, the plain sentence
 * for its row, and reason codes in words. No React and no fetching; screens call these.
 */
import type { components } from "@/api/types";
import { formatDuration, type TimelineStep } from "@/components/ui/StepTimeline";
import type { StepState, Tone } from "@/components/ui/status";
import { formatNumber } from "@/lib/format";
import { formatTenantDay } from "@/lib/tenantTime";
import { UPLOAD_MIME_BY_EXTENSION, uploadMime } from "@/lib/upload";

type Schemas = components["schemas"];
export type Document = Schemas["DocumentRead"];
export type ImportRun = Schemas["ImportRunRead"];
export type DocumentKind = Schemas["DocumentKind"];
export type DocumentGroup = Schemas["DocumentGroup"];

export const KIND_LABEL: Record<DocumentKind, string> = {
  quote: "Quote",
  po: "Purchase order",
  invoice: "Invoice",
  contract: "Contract",
  item_list: "Item list",
  email: "Email",
  other: "Other",
  unknown: "Not identified yet",
};

// ---------------------------------------------------------------- type picker

/** The types a buyer may choose at upload; leaving it unset is "Not sure". */
export type UploadKind = Extract<DocumentKind, "quote" | "po" | "invoice" | "contract" | "item_list">;
export const UPLOAD_KINDS = [
  "quote",
  "po",
  "invoice",
  "contract",
  "item_list",
] as const satisfies readonly UploadKind[];

type Choice = { label: string; formats: string; extensions: readonly string[]; hint: string };

const PDF = [".pdf"];
const SHEETS = [".csv", ".xlsx", ".xls"];

// Extensions match the API's KIND_MIMES (apps/api/app/models/document.py).
const CHOICES: Record<UploadKind, Choice & { plural: string }> = {
  quote: {
    label: "Quote",
    plural: "Quotes",
    formats: "PDF",
    extensions: PDF,
    hint: "Quote: APRON skips guessing the type and goes straight to reading prices.",
  },
  po: {
    label: "Purchase order",
    plural: "Purchase orders",
    formats: "CSV · XLSX",
    extensions: SHEETS,
    hint: "Purchase order: next you match its columns to APRON's fields.",
  },
  invoice: {
    label: "Invoice",
    plural: "Invoices",
    formats: "PDF · CSV · XLSX",
    extensions: [...PDF, ...SHEETS],
    hint: "Invoice: a PDF is read line by line; a spreadsheet goes to column mapping.",
  },
  contract: {
    label: "Contract",
    plural: "Contracts",
    formats: "PDF",
    extensions: PDF,
    hint: "Contract: APRON skips guessing the type and reads the dates and terms.",
  },
  item_list: {
    label: "Item list",
    plural: "Item lists",
    formats: "CSV · XLSX",
    extensions: SHEETS,
    hint: "Item list: next you match its columns to APRON's fields.",
  },
};

const NOT_SURE: Choice = {
  label: "Not sure",
  formats: "",
  extensions: [...PDF, ...SHEETS, ".eml"],
  hint: "Not sure: APRON works out the type. An email is split into its attachments.",
};

export function uploadChoice(kind: UploadKind | undefined): Choice {
  return kind === undefined ? NOT_SURE : CHOICES[kind];
}

/** Whether `file` may be uploaded as `kind`. A file no type takes passes: the upload refuses it with its own message. */
export function fitsKind(file: File, kind: UploadKind | undefined): boolean {
  const mime = uploadMime(file);
  if (mime === null) return true;
  return uploadChoice(kind).extensions.some((extension) => UPLOAD_MIME_BY_EXTENSION[extension] === mime);
}

/** The types a stored file of this media type may be changed to (the API's KIND_MIMES). */
export function kindsForMime(mime: string | null): UploadKind[] {
  return UPLOAD_KINDS.filter((kind) =>
    CHOICES[kind].extensions.some((extension) => UPLOAD_MIME_BY_EXTENSION[extension] === mime),
  );
}

/** Why `file` does not fit `kind`, and the way out when the picker offers "Not sure". */
export function kindMismatchMessage(file: File, kind: UploadKind, switchable = true): string {
  if (switchable && uploadMime(file) === "message/rfc822")
    return "An email goes in as Not sure, and APRON reads each attachment.";
  const choice = CHOICES[kind];
  const accepted = `${choice.plural} come in as ${choice.formats.replaceAll(" · ", " or ")}.`;
  return switchable ? `${accepted} Switch to Not sure and APRON will work out what this file is.` : accepted;
}

// ---------------------------------------------------------------- pipeline meta

const STAGES = ["parse", "sender_check", "classify", "embed", "extract"] as const;
type StageName = (typeof STAGES)[number];
type Stage = { status: string; startedAt: string | null; finishedAt: string | null };

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function text(value: unknown): string | null {
  return typeof value === "string" && value.trim() !== "" ? value : null;
}

/** The stages recorded in `meta.pipeline` (apps/api/app/jobs/pipeline.py), keyed by name. */
function pipelineStages(meta: Document["meta"]): Partial<Record<StageName, Stage>> {
  const pipeline = meta.pipeline;
  const stages: Partial<Record<StageName, Stage>> = {};
  if (!isRecord(pipeline)) return stages;
  for (const name of STAGES) {
    const entry = pipeline[name];
    if (!isRecord(entry)) continue;
    stages[name] = {
      status: text(entry.status) ?? "queued",
      startedAt: text(entry.started_at),
      finishedAt: text(entry.finished_at),
    };
  }
  return stages;
}

const TABULAR_MIMES: ReadonlySet<string> = new Set([
  "text/csv",
  "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
  "application/vnd.ms-excel",
]);

/** A spreadsheet stops at classified until its columns are mapped. */
export function isSpreadsheet(document: Pick<Document, "mime">): boolean {
  return TABULAR_MIMES.has(document.mime ?? "");
}

function isEmail(document: Document): boolean {
  return document.kind === "email" || document.mime === "message/rfc822";
}

// ---------------------------------------------------------------- groups

/**
 * Where a document stands; mirrors the API's `_group_predicates` (apps/api/app/routers/documents.py).
 * `importStatus` is a spreadsheet's latest import run status, undefined before any run.
 */
export function documentGroup(document: Document, importStatus: string | undefined): DocumentGroup {
  const { status } = document;
  const dead = Object.values(pipelineStages(document.meta)).some((stage) => stage.status === "dead");
  if (status === "quarantined") return "held";
  if (status === "failed" || (dead && status !== "extracted" && status !== "review")) return "failed";
  if (status === "review") return "needs_you";
  if (status === "extracted") return "done";
  if (status === "classified" && isSpreadsheet(document)) {
    if (importStatus === undefined) return "needs_you";
    if (importStatus === "queued" || importStatus === "running") return "working";
    return importStatus === "done" ? "done" : "failed";
  }
  if (status === "classified" && document.kind === "email") return "done";
  return "working";
}

/** Whether Retry can restart this document; mirrors the API's `_stopped` (routers/documents.py). */
export function isRetryable(document: Document): boolean {
  if (document.status === "quarantined" || document.status === "extracted") return false;
  if (document.status === "failed") return true;
  return Object.values(pipelineStages(document.meta)).some(
    (stage) => stage.status === "dead" || stage.status === "failed",
  );
}

/** The inbox tabs; "Needs you" reads held and failed documents too. */
export const TABS = {
  needs_you: ["needs_you", "held", "failed"],
  working: ["working"],
  done: ["done"],
} as const satisfies Record<string, readonly DocumentGroup[]>;
export type Tab = keyof typeof TABS;

export function tabOf(group: DocumentGroup): Tab {
  return group === "working" || group === "done" ? group : "needs_you";
}

/** Still moving through the pipeline, so the list keeps polling fast. */
export function isInFlight(document: Document): boolean {
  return (
    documentGroup(document, undefined) === "working" ||
    Object.values(pipelineStages(document.meta)).some(
      (stage) => stage.status === "running" || stage.status === "queued",
    )
  );
}

// ---------------------------------------------------------------- reasons

export type Reason = { title: string; text: string; stage: StageName };

// What the person does about each stop, in words (codes from apps/api/app/jobs and services).
const REVIEW_REASONS: Record<string, Reason> = {
  no_text_layer: {
    title: "No text to read",
    text: "This PDF has no text layer, likely a scan. Upload a text PDF or the original email.",
    stage: "parse",
  },
  encrypted: {
    title: "Password protected",
    text: "This PDF is password protected. Upload an unlocked copy.",
    stage: "parse",
  },
  too_many_pages: {
    title: "Too many pages",
    text: "This PDF has more pages than APRON reads at once. Upload the pages with the prices.",
    stage: "parse",
  },
  classification_confidence: {
    title: "Type unclear",
    text: "APRON could not tell what this file is. Pick its type in Check.",
    stage: "classify",
  },
  no_text: { title: "No text found", text: "No readable text was found in this file.", stage: "extract" },
  model_refused: {
    title: "Couldn't read",
    text: "APRON could not read this file. Check it by hand.",
    stage: "extract",
  },
  extraction_checks: {
    title: "Lines didn't check out",
    text: "Some lines did not match the file's text, so nothing was saved.",
    stage: "extract",
  },
  no_lines: { title: "No price lines", text: "No price lines were found in this file.", stage: "extract" },
  supplier_unresolved: {
    title: "Supplier unknown",
    text: "The supplier in this file is not one of yours yet. Pick it in Check.",
    stage: "extract",
  },
  nothing_persistable: { title: "Lines incomplete", text: "No line had enough detail to save.", stage: "extract" },
  contract_pages_missing: { title: "No contract pages", text: "No contract pages were found.", stage: "extract" },
  contract_page_reconstruction_failed: {
    title: "Couldn't read pages",
    text: "The contract pages could not be put back together.",
    stage: "extract",
  },
  contract_validation_failed: {
    title: "Terms didn't check out",
    text: "The contract terms did not pass checks.",
    stage: "extract",
  },
  contract_supplier_missing: {
    title: "Supplier unknown",
    text: "The contract does not name a known supplier.",
    stage: "extract",
  },
};

const DATES_UNCLEAR: Reason = {
  title: "Dates unclear",
  text: "The contract dates are missing or unclear.",
  stage: "extract",
};

const STAGE_DOING: Record<StageName, string> = {
  parse: "Reading the file",
  sender_check: "Checking the sender",
  classify: "Identifying the type",
  embed: "Preparing the pages",
  extract: "Reading the contents",
};

function isStageName(value: string): value is StageName {
  return (STAGES as readonly string[]).includes(value);
}

function senderFacts(document: Document): { name: string | null; domain: string | null } {
  const from = isRecord(document.meta.original_from) ? document.meta.original_from : {};
  const address = text(from.address) ?? text(document.meta.header_from);
  return { name: text(from.display_name), domain: address?.split("@").pop()?.toLowerCase() ?? null };
}

function senderSentence(document: Document, codes: readonly string[]): string {
  const { name, domain } = senderFacts(document);
  const parts: string[] = [];
  if (codes.includes("display_name_claims_known_supplier")) {
    parts.push(
      name !== null && domain !== null
        ? `Claims to be ${name}, sent from ${domain}, which is not their domain.`
        : "Claims to be a known supplier, sent from another domain.",
    );
  } else if (codes.includes("lookalike_domain")) {
    parts.push(
      domain !== null
        ? `Sent from ${domain}, which looks like a known supplier's domain but is not.`
        : "Sent from a domain that looks like a known supplier's.",
    );
  }
  if (codes.includes("unauthenticated_headers")) parts.push("The sender could not be verified.");
  return parts.length > 0 ? parts.join(" ") : "The sender did not check out.";
}

/** Why a document stopped, in words; null while it is moving or done. Never shows a raw code. */
export function documentReason(document: Document): Reason | null {
  const raw = text(document.meta.status_reason) ?? "";
  if (document.status === "quarantined") {
    return {
      title: "Held for safety",
      text: senderSentence(
        document,
        raw.split(",").map((code) => code.trim()),
      ),
      stage: "sender_check",
    };
  }
  if (document.status === "failed") {
    return {
      title: "Couldn't read",
      text: "APRON could not read text from this file. Upload a text PDF or the original email.",
      stage: "parse",
    };
  }
  const dead = STAGES.find((name) => pipelineStages(document.meta)[name]?.status === "dead");
  if (document.status !== "review" && dead === undefined) return null;

  const [code = "", detail = ""] = raw.split(":").map((part) => part.trim());
  const deadStage = code === "stage_dead" && isStageName(detail) ? detail : dead;
  if (deadStage !== undefined) {
    return {
      title: "Couldn't finish",
      text: `${STAGE_DOING[deadStage]} failed after several tries.`,
      stage: deadStage,
    };
  }
  if (code.startsWith("contract_") && (code.includes("date") || code.includes("expiry"))) return DATES_UNCLEAR;
  return (
    REVIEW_REASONS[code] ?? {
      title: "Needs a look",
      text: "APRON stopped and needs a person to look at this file.",
      stage: "extract",
    }
  );
}

// ---------------------------------------------------------------- steps

function stepState(stage: Stage | undefined): StepState {
  switch (stage?.status) {
    case "completed":
      return "done";
    case "running":
      return "current";
    case "review":
      return "need";
    case "dead":
    case "failed":
      return "failed";
    default:
      return "todo";
  }
}

function times(stage: Stage | undefined): Pick<TimelineStep, "startedAt" | "finishedAt"> {
  return { startedAt: stage?.startedAt ?? null, finishedAt: stage?.finishedAt ?? null };
}

const READS: Partial<Record<DocumentKind, { doing: string; done: string; detail: string; unit?: string }>> = {
  quote: {
    doing: "Reading prices",
    done: "Read prices",
    detail: "each quoted line becomes a typed price",
    unit: "price line",
  },
  invoice: {
    doing: "Reading invoice lines",
    done: "Read invoice lines",
    detail: "each billed line and its price",
    unit: "invoice line",
  },
  contract: { doing: "Reading clauses", done: "Read clauses", detail: "dates, notice period and renewal terms" },
};
const READ_ANY = { doing: "Reading", done: "Read the file", detail: "what the file says" };

function extractedLines(document: Document): number | null {
  const extraction = document.meta.extraction;
  return isRecord(extraction) && Array.isArray(extraction.lines) ? extraction.lines.length : null;
}

function plural(count: number, unit: string): string {
  return `${formatNumber(String(count))} ${unit}${count === 1 ? "" : "s"}`;
}

export type StepsInput = { document: Document; run: ImportRun | undefined; supplierName: string | undefined };

/** Every step of a document, for the timeline and the row's step track. */
export function documentSteps({ document, run, supplierName }: StepsInput): TimelineStep[] {
  const stages = pipelineStages(document.meta);
  const email = isEmail(document);
  const spreadsheet = isSpreadsheet(document);
  const reason = documentReason(document);

  const noun = email ? "email" : spreadsheet ? "columns" : "text";
  const parse = stages.parse;
  const columns = document.meta.columns;
  const pages = document.meta.page_count;
  const parseDetail =
    spreadsheet && Array.isArray(columns)
      ? plural(columns.length, "column") + " found"
      : typeof pages === "number"
        ? plural(pages, "page")
        : undefined;
  const steps: TimelineStep[] = [
    {
      key: "received",
      label: "Received",
      detail: email ? "email stored" : document.source === "upload" ? "uploaded" : "stored",
      state: "done",
      startedAt: document.created_at,
    },
    {
      key: "parse",
      label: parse?.status === "running" ? `Reading ${noun}` : `Read ${noun}`,
      ...(parse?.status === "completed" && parseDetail !== undefined ? { detail: parseDetail } : {}),
      state: stepState(parse),
      ...times(parse),
    },
  ];

  if (email || stages.sender_check !== undefined || reason?.stage === "sender_check") {
    const sender = stages.sender_check;
    const { domain } = senderFacts(document);
    const senderDetail =
      domain === null
        ? undefined
        : supplierName !== undefined
          ? `${domain} belongs to ${supplierName}`
          : `${domain} is not a known supplier yet`;
    steps.push({
      key: "sender_check",
      label:
        sender?.status === "running"
          ? "Checking sender"
          : sender?.status === "completed"
            ? "Sender checked"
            : "Check sender",
      ...(sender?.status === "completed" && senderDetail !== undefined ? { detail: senderDetail } : {}),
      state: stepState(sender),
      ...times(sender),
    });
  }

  const classify = stages.classify;
  const chosen = document.meta.kind_source === "user";
  if (chosen && classify?.status !== "dead") {
    steps.push({
      key: "classify",
      label: "Identify skipped",
      detail: `you chose ${KIND_LABEL[document.kind]}`,
      state: "skipped",
    });
  } else {
    steps.push({
      key: "classify",
      label:
        classify?.status === "running"
          ? "Identifying"
          : classify?.status === "completed" && document.kind !== "unknown"
            ? `Identified as ${KIND_LABEL[document.kind]}`
            : "Identify",
      state: stepState(classify),
      ...times(classify),
    });
  }

  if (spreadsheet) {
    const mapState: StepState = run !== undefined ? "done" : document.status === "classified" ? "need" : "todo";
    steps.push({
      key: "map",
      label: run === undefined ? "Map columns" : "Columns mapped",
      ...(mapState === "need" ? { detail: "match its columns to APRON's fields" } : {}),
      state: mapState,
    });
    const importState: StepState =
      run?.status === "running"
        ? "current"
        : run?.status === "done"
          ? "done"
          : run?.status === "failed" || run?.status === "dead"
            ? "failed"
            : "todo";
    steps.push({
      key: "import",
      label: importState === "current" ? "Importing rows" : importState === "done" ? "Imported rows" : "Import rows",
      ...(run?.status === "done" ? { detail: plural(run.rows_total, "row") } : {}),
      state: importState,
      startedAt: run?.started_at ?? null,
      finishedAt: run?.finished_at ?? null,
    });
  } else if (!email) {
    // The page prep (embed) and the extraction read as one step: reading the file's contents.
    const { embed, extract } = stages;
    const read = READS[document.kind] ?? READ_ANY;
    const state: StepState = [embed, extract].some((stage) => stage?.status === "dead" || stage?.status === "failed")
      ? "failed"
      : extract?.status === "review"
        ? "need"
        : extract?.status === "completed" || document.status === "extracted"
          ? "done"
          : embed?.status === "running" || embed?.status === "completed" || extract?.status === "running"
            ? "current"
            : "todo";
    const lines = extractedLines(document);
    steps.push({
      key: "extract",
      label: state === "current" ? read.doing : read.done,
      detail:
        state === "done" && lines !== null && READS[document.kind]?.unit !== undefined
          ? plural(lines, READS[document.kind]?.unit ?? "line")
          : read.detail,
      state,
      startedAt: embed?.startedAt ?? extract?.startedAt ?? null,
      finishedAt: state === "current" ? null : (extract?.finishedAt ?? embed?.finishedAt ?? null),
    });
    if (document.kind === "quote" && state !== "done") {
      steps.push({
        key: "compare",
        label: "Compare",
        detail: "against your baseline and other quotes for the same items",
        state: "todo",
      });
    }
  }

  // The step a stop belongs to carries it: held or failed is red, review needs a person.
  if (reason !== null) {
    const key = reason.stage === "embed" ? "extract" : reason.stage;
    const step = steps.find((candidate) => candidate.key === key);
    if (step !== undefined) {
      step.state = document.status === "review" ? "need" : "failed";
      step.detail = reason.title;
      if (key === "sender_check" && document.status === "quarantined") step.label = "Sender held";
    }
  }
  return steps;
}

/** A step running past this reads "longer than usual", in neutral words. */
export const LONG_RUNNING_MS = 2 * 60_000;

/** The running step and how long it has run, if any. */
export function runningStep(
  steps: readonly TimelineStep[],
  now: number,
): { step: TimelineStep; elapsed: number } | null {
  const step = steps.find((candidate) => candidate.state === "current");
  if (step === undefined || !step.startedAt) return null;
  return { step, elapsed: Math.max(0, now - Date.parse(step.startedAt)) };
}

// ---------------------------------------------------------------- rows

export type RowStatus = {
  tone: Tone;
  text: string;
  detail: string | null;
  /** Step states for the row's track, while APRON is working on it. */
  track: StepState[] | null;
  action: "map" | "review" | null;
};

/** One row's plain sentence: what is happening, the detail beside it, and the button a person needs. */
export function rowStatus(input: StepsInput & { now: number }): RowStatus {
  const { document, run, supplierName, now } = input;
  const reason = documentReason(document);
  const about = [document.kind === "unknown" ? null : KIND_LABEL[document.kind], supplierName ?? null]
    .filter((part) => part !== null)
    .join(" · ");
  const detail = about === "" ? null : about;

  switch (documentGroup(document, run?.status)) {
    case "held":
      return { tone: "bad", text: "Held for safety", detail: reason?.text ?? null, track: null, action: "review" };
    case "failed":
      if (document.status === "classified" && run !== undefined)
        return { tone: "bad", text: "Import failed", detail, track: null, action: null };
      return {
        tone: "bad",
        text: reason?.title ?? "Couldn't finish",
        detail: reason?.text ?? null,
        track: null,
        action: null,
      };
    case "needs_you":
      if (document.status === "classified")
        return { tone: "need", text: mapLabel(document), detail, track: null, action: "map" };
      return {
        tone: "need",
        text: reason?.title ?? "Needs a look",
        detail: reason?.text ?? null,
        track: null,
        action: "review",
      };
    case "done": {
      if (run !== undefined) {
        // Rows that reached the ledger; rejected and already-imported rows are not "imported".
        const imported = run.inserted + run.updated;
        const text =
          imported === 0 && run.skipped > 0 ? "Nothing new" : `${plural(imported, "row")} imported`;
        return { tone: "ok", text, detail, track: null, action: null };
      }
      const lines = extractedLines(document);
      const unit = READS[document.kind]?.unit;
      return {
        tone: "ok",
        text: lines !== null && unit !== undefined ? plural(lines, unit) : "Done",
        detail,
        track: null,
        action: null,
      };
    }
    case "working": {
      if (document.status === "classified" && run !== undefined)
        return { tone: "work", text: "Importing rows", detail, track: null, action: null };
      const steps = documentSteps(input);
      const track = steps.map((step) => step.state);
      const running = runningStep(steps, now);
      if (running === null) return { tone: "idle", text: "Queued", detail, track, action: null };
      return {
        tone: "work",
        text: `${running.step.label} · ${formatDuration(running.elapsed)}`,
        detail: running.elapsed > LONG_RUNNING_MS ? "longer than usual" : detail,
        track,
        action: null,
      };
    }
  }
}

// ---------------------------------------------------------------- detail facts

function isKind(value: string): value is DocumentKind {
  return value in KIND_LABEL;
}

/** How the type was decided. The classifier's confidence is a model number, so it never reaches the screen (golden rule 2). */
export function typeSource(document: Document): { how: string | null; note: string | null } {
  const classification = isRecord(document.meta.classification) ? document.meta.classification : {};
  if (document.meta.kind_source === "user") {
    const guess = text(classification.kind);
    const note =
      classification.disagrees_with_user === true && guess !== null && isKind(guess)
        ? `The file reads more like ${/^[aeiou]/i.test(guess) ? "an" : "a"} ${KIND_LABEL[guess].toLowerCase()}. Your choice stands.`
        : null;
    return { how: "you chose", note };
  }
  if (document.kind === "unknown") return { how: null, note: null };
  return { how: "detected from the file", note: null };
}

const SUPPLIER_MATCH: Record<NonNullable<Document["supplier_match"]>, string> = {
  sender_domain: "matched by sender domain",
  file: "named in the file",
  buyer: "you chose",
};

/** How the supplier was matched, as the API recorded it (#784). */
export function supplierSource(document: Document): string | null {
  return document.supplier_match === null ? null : SUPPLIER_MATCH[document.supplier_match];
}

/** "Map 2 columns" when the API counted the required fields still without a column (#784). */
export function mapLabel(document: Pick<Document, "columns_to_map">): string {
  const left = document.columns_to_map;
  return left === null || left === 0 ? "Map columns" : `Map ${plural(left, "column")}`;
}

/** Where the document came from, e.g. "forwarded to in+key@example". */
export function arrival(document: Document, ingestAddress: string | null): string {
  switch (document.source) {
    case "upload":
      return "uploaded";
    case "csv":
      return "imported file";
    case "email":
      return ingestAddress === null ? "forwarded by email" : `forwarded to ${ingestAddress}`;
    case "gmail":
    case "graph":
      return "from the connected mailbox";
  }
}

/** The sender's address for an email, for the detail header. */
export function senderAddress(document: Document): string | null {
  const from = isRecord(document.meta.original_from) ? document.meta.original_from : {};
  return text(from.address) ?? text(document.meta.header_from);
}

/** "820 KB", "6.8 MB": a file size for display. */
export function formatBytes(bytes: number): string {
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024)).toString()} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

/** "now", "4 min", "2 h", then the tenant's calendar day. */
export function ageLabel(iso: string, now: number, timezone: string | undefined): string {
  const ms = now - Date.parse(iso);
  if (ms < 60_000) return "now";
  if (ms < 3_600_000) return `${Math.floor(ms / 60_000).toString()} min`;
  if (ms < 86_400_000) return `${Math.floor(ms / 3_600_000).toString()} h`;
  return formatTenantDay(iso, timezone);
}

type ReviewRef = Pick<Schemas["ReviewItemOut"], "id" | "subject_type" | "subject_id">;

/**
 * The /review search that opens the document's Check item, or the item of the email it came in
 * (a held attachment's item is on its email); none opens the queue itself.
 */
export function reviewSearch(document: Document, openItems: readonly ReviewRef[]): { id?: string } {
  const subjects = [document.id, document.parent_document_id];
  const item = openItems.find(
    (candidate) => candidate.subject_type === "document" && subjects.includes(candidate.subject_id),
  );
  return item === undefined ? {} : { id: item.id };
}
