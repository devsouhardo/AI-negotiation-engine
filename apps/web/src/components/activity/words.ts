/**
 * Plain words for the codes the activity API returns: jobs, tools, results, record
 * types and audit actions. The screen shows only these words; the codes stay in the
 * API and its exports, and an unmapped code reads as a sentence made from the code.
 */
import type { components } from "@/api/types";
import type { Tone } from "@/components/ui/status";
import { formatTenantDate, formatTenantDay } from "@/lib/tenantTime";

type Schemas = components["schemas"];
type Run = Schemas["RunOut"];
type ToolRule = Schemas["ToolRuleOut"];

/** "draft_ask" reads "Draft ask": the fallback for a code with no entry below. */
export function codeWords(code: string): string {
  const words = code.replaceAll(/[_.]+/gu, " ").trim();
  return words.charAt(0).toUpperCase() + words.slice(1);
}

// agent_run.kind is the prompt name (apps/api/app/ai/prompts), plus the seed's scan job.
const JOBS: Record<string, string> = {
  classify_document: "Identify a document",
  extract_quote: "Read a quote",
  extract_invoice: "Read an invoice",
  extract_contract: "Read a contract",
  classify_line: "Sort a price line",
  match_item: "Match an item",
  classify_reply: "Read a supplier reply",
  draft_ask: "Draft an ask",
  rfq_wording: "Word a quote request",
  scan_opportunities: "Look for savings",
  ping: "Check the AI connection",
};

/** The jobs the "Any job" filter offers, as [code, words]. */
export const JOB_OPTIONS = Object.entries(JOBS);

export function jobLabel(kind: string): string {
  return JOBS[kind] ?? codeWords(kind);
}

// apps/api/app/tools/permissions.py TOOL_MATRIX.
const TOOLS: Record<string, string> = {
  extract_quote: "Read a quote",
  extract_contract: "Read a contract",
  classify_document: "Identify a document",
  classify_reply: "Read a supplier reply",
  draft_ask: "Draft an ask",
  search_evidence: "Search the evidence",
  pdf_parse: "Read a PDF",
  eml_unwrap: "Unwrap an email",
  line_classify: "Sort price lines",
  item_match: "Match items",
  normalize: "Put prices in one unit",
  compare: "Compare prices",
  calc_savings: "Work out the saving",
  retrieve_evidence: "Find evidence",
  draft_message: "Draft a message",
  send_supplier_message: "Send to a supplier",
  create_po: "Create a purchase order",
  change_policy: "Change policy",
  modify_contract: "Change a contract",
};

export function toolLabel(tool: string): string {
  return TOOLS[tool] ?? codeWords(tool);
}

// What stands between the AI and each action, in words; the API's own text is the fallback.
const CHECKED_BY: Record<string, string> = {
  extract_quote: "number checks before any row is written",
  extract_contract: "number checks before any row is written",
  classify_reply: "reply checks before a counter is linked",
  draft_ask: "policy and evidence checks before anyone sees it",
  draft_message: "policy and evidence checks before anyone sees it",
  search_evidence: "not-cited suppliers removed first",
  retrieve_evidence: "not-cited suppliers removed first",
  send_supplier_message: "a person approves; it opens in your mail app, APRON never sends",
  create_po: "a person does it",
  change_policy: "admin only, in Policy",
  modify_contract: "admin only",
};

export function checkedBy(rule: ToolRule): string {
  return CHECKED_BY[rule.tool] ?? (rule.requires === "" ? "nothing: it only reads and produces facts" : rule.requires);
}

export type MayState = "yes" | "after_approval" | "never";

/** "never" for a human-only action, "after approval" for one only the control plane runs. */
export function mayState(rule: ToolRule): MayState {
  if (!rule.agent_may_call) return "never";
  return rule.requires.startsWith("control plane only") ? "after_approval" : "yes";
}

export type RunStatus = "ok" | "blocked" | "error";

// A blocked run is held for safety and a failed one broke: both red, each with its reason.
const RESULTS: Record<RunStatus, { tone: Tone; label: string }> = {
  ok: { tone: "ok", label: "Completed" },
  blocked: { tone: "bad", label: "Blocked" },
  error: { tone: "bad", label: "Failed" },
};

export function runResult(status: string): { tone: Tone; label: string } {
  return status in RESULTS ? RESULTS[status as RunStatus] : { tone: "idle", label: codeWords(status) };
}

/** "10:14" for a run on the tenant's current day (as of `now`, epoch ms), its day before that. */
export function runTime(createdAt: string, now: number, timezone: string | undefined): string {
  if (formatTenantDay(createdAt, timezone) !== formatTenantDay(new Date(now).toISOString(), timezone)) {
    return formatTenantDay(createdAt, timezone);
  }
  return formatTenantDate(createdAt, timezone, { hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
}

// Document.source (apps/api/app/models/document.py).
const ARRIVED: Record<string, string> = {
  upload: "uploaded",
  email: "arrived by email",
  gmail: "from the Gmail mailbox",
  graph: "from the Outlook mailbox",
  csv: "from a CSV import",
};

/** "Invoice from Apex Packaging · arrived by email": what a run worked on and how it came in. */
export function runSubject(run: Run): string {
  const name = run.subject_name ?? (run.subject_type === null ? "No record" : recordLabel(run.subject_type));
  const arrived = run.subject_source === null ? undefined : ARRIVED[run.subject_source];
  return arrived === undefined ? name : `${name} · ${arrived}`;
}

// Which safety check held a run, read from the reason the control plane wrote, and
// the button a person needs next. Unknown reasons fall back to the generic pair.
const CHECKS: ReadonlyArray<{ match: RegExp; step: string; action: string }> = [
  { match: /^sender unverified/iu, step: "Checked the sender", action: "Review sender" },
  { match: /instruction/iu, step: "Scanned the text for instructions", action: "Review the document" },
  { match: /^firewall/iu, step: "Checked each claim against its evidence", action: "Review the draft" },
  { match: /against baseline/iu, step: "Checked the price against its baseline", action: "Review the price" },
  { match: /^model refused/iu, step: "The model declined", action: "Open the record" },
];

export function safetyCheck(reason: string | null): { step: string; action: string } {
  return (
    CHECKS.find((check) => reason !== null && check.match.test(reason)) ?? {
      step: "A safety check stopped it",
      action: "Open the record",
    }
  );
}

// tool_denied reasons (apps/api/app/ai/tools.py).
const DENIALS: Record<string, string> = {
  tool_not_permitted: "refused: not something the AI may do",
  caller_not_permitted: "refused: this job may not ask for it",
};

export function denialText(reason: string | null): string {
  return (reason === null ? undefined : DENIALS[reason]) ?? "refused by the permission list";
}

// audit_log.entity_type values a person filters by; the API's other types read as their code's words.
export const RECORD_OPTIONS: ReadonlyArray<[string, string]> = [
  ["document", "Document"],
  ["supplier", "Supplier"],
  ["canonical_item", "Item"],
  ["contract", "Contract"],
  ["opportunity", "Saving found"],
  ["negotiation", "Negotiation"],
  ["negotiation_message", "Ask or reply"],
  ["approval", "Approval"],
  ["review_item", "Question"],
  ["savings_event", "Savings ledger"],
  ["invoice", "Invoice"],
  ["supplier_quote", "Quote"],
  ["rfq", "Quote request"],
  ["negotiation_policy", "Policy"],
  ["tenant_settings", "Workspace settings"],
  ["mailbox_connection", "Mailbox"],
  ["agent_run", "AI run"],
];

const RECORDS = new Map(RECORD_OPTIONS);

export function recordLabel(entityType: string): string {
  return RECORDS.get(entityType) ?? codeWords(entityType);
}

// audit_log.actor_type: a person's row carries their name from the API.
export function auditActor(row: Schemas["AuditOut"]): string {
  if (row.actor_name) return row.actor_name;
  if (row.actor_type === "agent") return "APRON AI";
  if (row.actor_type === "system") return "APRON";
  return "A person";
}

// The audit actions people meet most; any other reads as its code's words.
const ACTIONS: Record<string, string> = {
  "review.resolved": "Answered a question",
  "review.auto_resolved": "Answered a question automatically",
  "document.status": "Moved a document on",
  "document.quarantined": "Held a document",
  "email.ingested": "Received an email",
  "import.finished": "Finished an import",
  "opportunity.create": "Found a saving",
  "opportunity.dismiss": "Dismissed a saving",
  "negotiation.create": "Started a negotiation",
  "negotiation.transition": "Moved a negotiation on",
  "negotiation_message.draft": "Drafted an ask",
  "policy.update": "Changed the policy",
  "settings.autonomy_level": "Changed the autonomy level",
  "tenant_settings.update": "Changed workspace settings",
  "supplier.do_not_cite": "Changed do not cite",
  "tool_denied": "Refused an AI tool request",
  "digest.sent": "Sent the weekly digest",
};

export function auditAction(action: string): string {
  return ACTIONS[action] ?? codeWords(action);
}

const UUID = /[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/giu;
// Bookkeeping columns every row snapshot carries; they never say what changed.
const QUIET = new Set(["id", "tenant_id", "created_at", "updated_at"]);
const SHOWN = 3;

function shown(value: unknown): string {
  const text = typeof value === "string" ? value : JSON.stringify(value);
  // An id inside a snapshot reads as "id", not a UUID a person cannot use (#621).
  return text.replace(UUID, "id");
}

/**
 * "status pending to approved · target price 0.455": what an audit row changed, from its
 * before and after snapshots, values as the API stored them. Three changes at most.
 */
export function auditChange(
  before: Record<string, unknown> | null,
  after: Record<string, unknown> | null,
): string {
  const keys = [...new Set([...Object.keys(before ?? {}), ...Object.keys(after ?? {})])].filter(
    (key) => !QUIET.has(key),
  );
  const changes = keys.flatMap((key) => {
    const was = before?.[key];
    const now = after?.[key];
    if (JSON.stringify(was) === JSON.stringify(now)) return [];
    const label = key.replaceAll("_", " ");
    if (before === null || !(key in before)) return [`${label} ${shown(now)}`];
    if (after === null || !(key in after)) return [`${label} was ${shown(was)}`];
    return [`${label} ${shown(was)} to ${shown(now)}`];
  });
  const more = changes.length - SHOWN;
  return [...changes.slice(0, SHOWN), ...(more > 0 ? [`${more.toString()} more`] : [])].join(" · ");
}
