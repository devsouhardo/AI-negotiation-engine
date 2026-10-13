import type { components } from "@/api/types";
import { formatNumber } from "@/lib/format";
import { formatTenantDay } from "@/lib/tenantTime";

type ReviewItem = components["schemas"]["ReviewItemOut"];

export type ReviewKind = components["schemas"]["ReviewKind"];

export const REVIEW_KIND_LABELS: Record<ReviewKind, string> = {
  low_confidence_extraction: "Low confidence extraction",
  item_match: "Item match",
  pack_unresolved: "Pack unresolved",
  tax_unresolved: "Tax unresolved",
  sender_mismatch: "Sender mismatch",
  firewall_blocked: "Firewall blocked",
  fabricated_number: "Fabricated number",
  retention_blocked: "Retention blocked",
  contract_renewal: "Contract renewal",
  contract_expiry: "Contract expiry",
  assumption: "Assumption",
  baseline_changed: "Baseline changed",
  other: "Other",
};

export const REVIEW_KINDS = Object.keys(REVIEW_KIND_LABELS) as ReviewKind[];

export function reviewKindLabel(kind: ReviewKind): string {
  return REVIEW_KIND_LABELS[kind];
}

export function isReviewKind(value: string): value is ReviewKind {
  return Object.hasOwn(REVIEW_KIND_LABELS, value);
}

/** The review fields a question is written from; the API sends no more than this. */
export type ReviewFacts = Pick<ReviewItem, "kind" | "reason" | "subject_type" | "subject_summary" | "payload" | "names">;

/** What an open question holds up, which is how Check groups its list. */
export type ReviewBlocks = "comparison" | "document" | "savings" | "negotiation" | "contracts" | "other";

export const REVIEW_BLOCKS: Record<ReviewBlocks, string> = {
  comparison: "Blocks a comparison",
  document: "Blocks a document",
  savings: "Blocks savings",
  negotiation: "Blocks a negotiation",
  contracts: "Contracts",
  other: "Other",
};

const BLOCKS_ORDER = Object.keys(REVIEW_BLOCKS) as ReviewBlocks[];

const BLOCKS_BY_SUBJECT: Partial<Record<string, ReviewBlocks>> = {
  item: "comparison",
  canonical_item: "comparison",
  item_pack: "comparison",
  catalog_item: "comparison",
  quote_line: "comparison",
  document: "document",
  savings_event: "savings",
  opportunity: "savings",
  negotiation: "negotiation",
  negotiation_message: "negotiation",
  contract: "contracts",
  contract_constraint: "contracts",
};

/** supplier = text a supplier wrote (untrusted, shown as quoted data); yours = your own records; check = what APRON's check found. */
export type ReviewEvidence = { source: "supplier" | "yours" | "check"; label: string; text: string };

/** One answer the detail offers; each maps to a typed review action. */
export type ReviewAnswerAction =
  | "confirm_proposed_pack"
  | "confirm_pack"
  | "tax_excluded"
  | "tax_included"
  | "attribute_supplier"
  | "classify_reply"
  | "link_item"
  | "acknowledge"
  | "notice_sent"
  | "discard";

export type ReviewAnswer = { action: ReviewAnswerAction; label: string };

export type ReviewDescription = {
  blocks: ReviewBlocks;
  /** The list title and detail heading: a plain question, or a plain statement of what happened. */
  question: string;
  /** Who or what the question is about, under the title: a supplier, a file, an item. */
  context: string | null;
  /** Why APRON stopped instead of guessing. */
  why: string;
  evidence: ReviewEvidence[];
  answers: ReviewAnswer[];
  /** What answering changes. */
  after: string;
};

const LABELS: Record<ReviewAnswerAction, string> = {
  confirm_proposed_pack: "Yes, confirm the proposed size",
  confirm_pack: "Confirm pack size",
  tax_excluded: "Price is before tax",
  tax_included: "Price includes tax at this rate",
  attribute_supplier: "It is from this supplier",
  classify_reply: "Classify reply",
  link_item: "Same item",
  acknowledge: "Acknowledge and clear the alert",
  notice_sent: "Record notice sent",
  discard: "Dismiss with this reason",
};

const answer = (action: ReviewAnswerAction, label = LABELS[action]): ReviewAnswer => ({ action, label });

const DISMISS_ONLY = [answer("discard")];
const AFTER_DISMISS = "Dismissing closes this question with your reason. Nothing else changes and nothing is sent to anyone.";
const NORMALIZATION = "Normalization requires review: ";

/** Codes in a reason become words: "missing_unit" reads "missing unit". */
function words(text: string): string {
  return text.replace(NORMALIZATION, "").replaceAll("_", " ").trim();
}

function sentence(text: string): string {
  const plain = words(text);
  if (plain === "") return "";
  const capital = `${plain.charAt(0).toUpperCase()}${plain.substring(1)}`;
  return /[.!?]$/u.test(capital) ? capital : `${capital}.`;
}

function day(value: string): string {
  // Date-only values are calendar days and never shift with the tenant timezone.
  return formatTenantDay(value, undefined);
}

function days(count: string): string {
  return `${count} ${count === "1" ? "day" : "days"}`;
}

/** The API joins a supplier item or contract to its supplier as "subject · supplier". */
export function splitSummary(summary: string | null): { head: string | null; supplier: string | null } {
  if (summary === null) return { head: null, supplier: null };
  const at = summary.lastIndexOf(" · ");
  return at === -1
    ? { head: summary, supplier: null }
    : { head: summary.substring(0, at), supplier: summary.substring(at + 3) };
}

function candidateNames(payload: ReviewFacts["payload"]): string[] {
  const candidates = payload?.candidates;
  if (!Array.isArray(candidates)) return [];
  return candidates.flatMap((candidate: unknown) =>
    typeof candidate === "object" && candidate !== null && "name" in candidate && typeof candidate.name === "string"
      ? [candidate.name]
      : [],
  );
}

const SENDER_CHECKS: Record<string, string> = {
  unauthenticated_headers: "the sender could not be authenticated",
  display_name_claims_known_supplier: "the sender's name claims one of your suppliers but the address is not theirs",
  lookalike_domain: "the sender's domain looks like one of your suppliers' but is not theirs",
  ambiguous_domain: "the sender's domain belongs to more than one of your suppliers",
  domain_not_known: "the sender's domain is not on any of your suppliers",
};

/** Reasons a file stops in the pipeline, as [title, why]. Prefix codes end with ":". */
const FILE_REASONS: [code: string, question: string, why: string][] = [
  ["classification_confidence", "What kind of document is this?", "APRON could not tell what kind of document this is, so it has read no prices from it."],
  ["supplier_unresolved", "Which supplier sent this document?", "APRON could not tell which supplier this document is from, so its prices are not used."],
  ["no_text_layer", "This file is a scan with no text APRON can read", "The PDF has no text layer. Upload a copy with text, or dismiss this."],
  ["encrypted", "This file is password protected", "APRON cannot open an encrypted PDF. Upload an unlocked copy, or dismiss this."],
  ["too_many_pages", "This file has too many pages to read", "The file is over APRON's page limit. Upload only the pages with prices, or dismiss this."],
  ["line_type", "Is this line goods, a fee or something else?", "APRON could not tell what kind of line this is, so it is left out of comparisons."],
  ["stage_dead:", "APRON could not finish reading this file", "A step kept failing after its retries, so the file stopped."],
  ["nothing_persistable:", "APRON found no lines it could keep in this file", "No line had everything a price needs, and APRON does not fill gaps."],
  ["lines_skipped:", "Some lines in this file were skipped", "APRON kept the lines it could read and skipped the rest rather than guess."],
  ["contract_", "APRON could not read this contract's terms", "Its parties, dates or pages were missing or unclear, so no term from it is used."],
];

function fileReason(reason: string): { question: string; why: string; detail: ReviewEvidence | null } {
  const found = FILE_REASONS.find(([code]) => (code.endsWith(":") || code.endsWith("_") ? reason.startsWith(code) : reason === code));
  if (found === undefined) return { question: "APRON could not read this file", why: sentence(reason), detail: null };
  const [code, question, why] = found;
  const detail = code.endsWith(":") ? words(reason.substring(code.length)) : "";
  const label = code === "stage_dead:" ? "Failed step" : "Skipped";
  return { question, why, detail: detail === "" ? null : { source: "check", label, text: detail } };
}

function describeContract(kind: ReviewKind, reason: string, summary: string | null): Omit<ReviewDescription, "blocks"> {
  const { head, supplier } = splitSummary(summary);
  const ref = head ?? "This contract";
  const contract: ReviewEvidence[] =
    head === null ? [] : [{ source: "yours", label: "Contract", text: supplier === null ? head : `${head} with ${supplier}` }];
  const answers = kind === "contract_renewal" ? [answer("acknowledge"), answer("notice_sent")] : [answer("acknowledge")];
  const after =
    kind === "contract_renewal"
      ? "Acknowledging or recording the notice clears this alert. The contract does not change and nothing is sent to the supplier."
      : "Acknowledging clears this alert. The contract does not change and nothing is sent to the supplier.";
  const base = { context: supplier, answers, after };

  const missed = /^notice deadline (\d{4}-\d{2}-\d{2}) missed, (auto-renews|expires) (\d{4}-\d{2}-\d{2})$/u.exec(reason);
  if (missed !== null) {
    const [, deadline = "", verb = "", end = ""] = missed;
    const renews = verb === "auto-renews";
    return {
      ...base,
      question: `${ref} ${verb} ${day(end)}. Notice deadline passed.`,
      why: `The notice deadline was ${day(deadline)}. ${renews ? "The contract renews on its own" : "The contract ends"} on ${day(end)}.`,
      evidence: [
        ...contract,
        { source: "yours", label: "Notice deadline", text: day(deadline) },
        { source: "yours", label: renews ? "Renews" : "Ends", text: day(end) },
      ],
    };
  }
  const due = /^renewal notice due (\d{4}-\d{2}-\d{2}) \((\d+) days\), term ends (\d{4}-\d{2}-\d{2})$/u.exec(reason);
  if (due !== null) {
    const [, deadline = "", left = "", end = ""] = due;
    return {
      ...base,
      question: `${ref} renewal notice is due ${day(deadline)}, in ${days(left)}`,
      why: `Send notice by ${day(deadline)} to stop or renegotiate the renewal. The term ends ${day(end)}.`,
      evidence: [
        ...contract,
        { source: "yours", label: "Notice deadline", text: day(deadline) },
        { source: "yours", label: "Term ends", text: day(end) },
      ],
    };
  }
  const expires = /^contract expires (\d{4}-\d{2}-\d{2}) \((\d+) days\)$/u.exec(reason);
  if (expires !== null) {
    const [, end = "", left = ""] = expires;
    return {
      ...base,
      question: `${ref} expires in ${days(left)}`,
      why: `The contract ends ${day(end)}. Decide whether to renew, renegotiate or let it end.`,
      evidence: [...contract, { source: "yours", label: "Ends", text: day(end) }],
    };
  }
  return { ...base, question: `${ref} needs a decision`, why: sentence(reason), evidence: contract };
}

/**
 * Turns a review item into the question Check asks: its group, a plain title, why APRON
 * stopped, the evidence, the answers it accepts and what answering changes. Built only
 * from the item's own fields; prices and dates are shown as the API wrote them.
 */
export function describeReview(item: ReviewFacts): ReviewDescription {
  const blocks = BLOCKS_BY_SUBJECT[item.subject_type] ?? "other";
  const { names } = item;
  const summary = item.subject_summary;
  const reason = item.reason;
  const generic = {
    context: summary,
    question: "APRON stopped here and needs a look",
    why: sentence(reason),
    evidence: [] as ReviewEvidence[],
    answers: DISMISS_ONLY,
    after: AFTER_DISMISS,
  };
  const described = ((): Omit<ReviewDescription, "blocks"> => {
    switch (item.kind) {
      case "pack_unresolved": {
        const { head } = item.subject_type === "catalog_item" ? splitSummary(summary) : { head: summary };
        const { supplier_name: supplier, item_name: itemName, pack_name: pack, base_unit: unit, proposed_units: proposed } = names;
        // A supplier item's own description is not one of your items.
        const yours = itemName ?? (item.subject_type === "catalog_item" ? null : head);
        const owner = supplier === null ? "" : `${supplier} `;
        // Units the pack row already holds, unconfirmed: asked as a yes or no.
        const proposal = proposed !== null && pack !== null && unit !== null ? { pack, unit, units: formatNumber(proposed) } : null;
        const quoted = names.quote_reference === null ? `${supplier ?? "Supplier"} item` : `${supplier ?? "Supplier"} quote ${names.quote_reference}`;
        return {
          context: itemName ?? head,
          question:
            proposal !== null
              ? `Is 1 ${owner}${proposal.pack} ${proposal.units} ${proposal.unit}?`
              : `How many units are in one ${owner}${pack ?? "pack"} of ${yours ?? head ?? "this item"}?`,
          why: "A price per pack cannot sit next to the others until APRON knows how many units the pack holds, and APRON never guesses a pack size.",
          evidence: [
            ...(names.quote_text === null ? [] : [{ source: "supplier" as const, label: quoted, text: names.quote_text }]),
            ...(yours === null ? [] : [{ source: "yours" as const, label: "Your item", text: yours }]),
          ],
          answers: [
            ...(proposal === null
              ? []
              : [answer("confirm_proposed_pack", `Yes, 1 ${proposal.pack} = ${proposal.units} ${proposal.unit}`)]),
            answer("confirm_pack"),
            answer("discard"),
          ],
          after: "APRON recalculates every price quoted in this pack, and the comparisons waiting on it pick them up. Nothing is sent to anyone.",
        };
      }
      case "tax_unresolved": {
        const onLine = item.subject_type === "quote_line";
        return {
          context: summary,
          question: `Does the price for ${summary ?? "this item"} include tax?`,
          why: "APRON cannot tell whether this price includes tax, so it will not compare it with prices that do not.",
          evidence: summary === null ? [] : [{ source: onLine ? "supplier" : "yours", label: onLine ? "Quote line" : "Your item", text: summary }],
          answers: onLine ? [answer("tax_excluded"), answer("tax_included"), answer("discard")] : DISMISS_ONLY,
          after: onLine
            ? "APRON recalculates this price with your tax answer, and the comparison picks it up. Nothing is sent to anyone."
            : AFTER_DISMISS,
        };
      }
      case "item_match": {
        const { head, supplier } = splitSummary(summary);
        const name = head ?? "this supplier item";
        const rows = /has (\d+) price rows?/u.exec(reason)?.[1];
        const candidates = candidateNames(item.payload);
        return {
          context: supplier,
          question: supplier === null ? `Which of your items is ${name}?` : `Which of your items is ${supplier}'s ${name}?`,
          why:
            rows === undefined
              ? "APRON's closest match was not close enough to use, and it never guesses an item."
              : `${rows} price rows wait because this supplier item is not matched to one of your items.`,
          evidence: [
            ...(head === null ? [] : [{ source: "supplier" as const, label: `${supplier ?? "Supplier"} item`, text: head }]),
            ...(candidates.length === 0 ? [] : [{ source: "yours" as const, label: "Closest of your items", text: candidates.join("; ") }]),
          ],
          answers: [answer("link_item"), answer("discard")],
          after: "Its prices join your comparisons under the item you pick, and this question closes. Nothing is sent to anyone.",
        };
      }
      case "sender_mismatch": {
        const codes = reason.split(",").map((code) => code.trim()).filter((code) => code !== "");
        const checks = codes.map((code) => SENDER_CHECKS[code] ?? words(code));
        const ambiguous = codes.includes("ambiguous_domain");
        const { supplier_name: claimed, sender_address: address } = names;
        return {
          context: address === null ? summary : `Sent from ${address}`,
          question: ambiguous
            ? "Which supplier sent this email?"
            : `Is this email really from ${claimed ?? "the supplier it names"}?`,
          why: `${sentence(checks.join(", and "))} ${ambiguous ? "APRON will not pick a supplier for it." : "APRON holds it unread until you decide."}`,
          evidence: [
            ...(summary === null ? [] : [{ source: "supplier" as const, label: "Email subject", text: summary }]),
            ...(address === null ? [] : [{ source: "supplier" as const, label: "Sent from", text: address }]),
            ...checks.map((check) => ({ source: "check" as const, label: "Sender check", text: sentence(check) })),
          ],
          answers: [answer("attribute_supplier"), answer("discard")],
          after: "Picking a supplier records this email as theirs. Nothing is read from it or sent to anyone.",
        };
      }
      case "low_confidence_extraction": {
        if (reason === "reply_classification") {
          return {
            context: summary,
            question: "What did the supplier answer?",
            why: "APRON could not read the supplier's reply with enough confidence, so the negotiation waits for you to say what they meant.",
            evidence: [],
            answers: [answer("classify_reply"), answer("discard")],
            after: "The negotiation moves on with the answer you pick. Nothing is sent to the supplier.",
          };
        }
        if (item.subject_type === "contract_constraint") {
          return {
            ...generic,
            question: "Is this contract term read right?",
            why: "APRON was not confident it read this clause right, so the term is not used until you check it.",
          };
        }
        const file = fileReason(reason);
        return {
          ...generic,
          question: file.question,
          why: file.why,
          evidence: file.detail === null ? [] : [file.detail],
        };
      }
      case "firewall_blocked":
      case "fabricated_number":
        return {
          ...generic,
          question:
            item.kind === "fabricated_number"
              ? "A drafted message has a number with no evidence behind it"
              : "A drafted message says something APRON cannot back up",
          why: `APRON's evidence check stopped this draft: ${words(reason)}. Nothing is sent until the claim is backed or removed.`,
          evidence: [{ source: "check", label: "Failed check", text: words(reason) }],
          after: "Fix or remove the claim on the negotiation. Dismissing closes this question; the draft stays blocked.",
        };
      case "retention_blocked":
        return { ...generic, question: "A retention rule is holding this file" };
      case "contract_renewal":
      case "contract_expiry":
        return describeContract(item.kind, reason, summary);
      case "baseline_changed":
        return {
          ...generic,
          context: names.supplier_name,
          question: `${names.item_name ?? "The"} baseline moved; the asked saving no longer holds`,
          why: "The price this negotiation was opened on changed, so the saving it asks for is no longer right. Submitting and sending wait until you have seen it.",
          answers: [answer("acknowledge", "Acknowledge and allow sending"), answer("discard")],
          after: "Acknowledging lets this negotiation be submitted and sent again. Nothing is sent by answering.",
        };
      case "other": {
        const prices = /^agreed_price_not_honoured: agreed (\S+) observed (\S+)$/u.exec(reason);
        if (prices !== null) {
          const [, agreed = "", observed = ""] = prices;
          return {
            ...generic,
            context: names.item_name,
            question: `${names.supplier_name === null ? "Invoiced" : `${names.supplier_name} invoiced`} ${observed}, you agreed ${agreed}`,
            why: "An invoice came in above the price you agreed, so this saving does not count as realized from it.",
            evidence: [
              { source: "supplier", label: "Invoiced, per unit", text: observed },
              { source: "yours", label: "Agreed, per unit", text: agreed },
            ],
          };
        }
        if (reason === "instruction_like_content") {
          return {
            ...generic,
            question: "This file has text that reads like instructions to APRON",
            why: "APRON treats supplier files as data only. It flagged text that tries to give instructions, so check the file is genuine.",
          };
        }
        return generic;
      }
      case "assumption":
        return generic;
    }
  })();
  return { blocks, ...described };
}

/** Items grouped by what they block, groups in a fixed order, API order kept inside each. */
export function groupReviews<T extends ReviewFacts>(items: readonly T[]): { blocks: ReviewBlocks; items: T[] }[] {
  return BLOCKS_ORDER.map((blocks) => ({
    blocks,
    items: items.filter((item) => describeReview(item).blocks === blocks),
  })).filter((group) => group.items.length > 0);
}

/** What an answered item was answered with, from its stored resolution. */
export function answeredSentence(resolution: ReviewItem["resolution"]): string | null {
  if (resolution === null) return null;
  const text = (key: string): string | null => {
    const value = resolution[key];
    return typeof value === "string" ? value : null;
  };
  switch (resolution.action) {
    case "confirm_pack": {
      const units = text("units_per_pack");
      return units === null ? "Pack confirmed" : `${formatNumber(units)} units per pack`;
    }
    case "confirm_tax":
      return resolution.tax_included === true
        ? `Tax included at a rate of ${text("tax_rate") ?? "the stated rate"}`
        : "Price is before tax";
    case "attribute_supplier":
      return "Filed under a supplier";
    case "mark_sender_trusted":
      return "Sender marked as trusted";
    case "classify_reply_manual":
      return `Reply read as ${text("kind") ?? "classified"}`;
    case "remove_claim":
      return "Claim removed from the draft";
    case "link_item":
      return "Mapped to one of your items";
    case "acknowledge":
      return "Acknowledged";
    case "notice_sent": {
      const sent = text("sent_on");
      return sent === null ? "Notice sent" : `Notice sent on ${day(sent)}`;
    }
    case "discard":
      return `Dismissed: ${text("reason") ?? "no reason given"}`;
    default:
      return "Answered";
  }
}

/** "today", "1 day", "4 days": a review item's age as the API counts it. */
export function reviewAge(ageDays: number): string {
  return ageDays === 0 ? "today" : days(String(ageDays));
}
