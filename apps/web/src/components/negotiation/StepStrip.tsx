import type { ReactElement } from "react";

import type { components } from "@/api/types";
import { StepTrack, type StepState } from "@/components/ui/status";
import { formatPrice } from "@/lib/format";
import {
  HUMAN_STEPS,
  isNegotiationState,
  negotiationSteps,
  type HumanStep,
  type NegotiationState,
} from "@/lib/negotiationActions";
import { formatTenantDateTime } from "@/lib/tenantTime";

import type { Firewall } from "./ClaimMarks";

type NegotiationDetail = components["schemas"]["NegotiationDetailOut"];
type Message = components["schemas"]["NegotiationMessageOut"];
type Approval = components["schemas"]["ApprovalOut"];
type AuditRow = components["schemas"]["AuditOut"];

/** When a state was last entered and by whom, from the negotiation's audit rows. */
export type Entry = { at: string; by: string | null };
export type Entries = Partial<Record<NegotiationState, Entry>>;

/**
 * The latest `negotiation.transition` into each state. A person is named only when
 * the API already gave us their name (owner, requester, decider); APRON's own jobs
 * read as "APRON".
 */
export function stateEntries(
  rows: readonly AuditRow[],
  names: Readonly<Record<string, string>>,
): Entries {
  const entries: Entries = {};
  const sorted = [...rows].sort((left, right) => left.created_at.localeCompare(right.created_at));
  for (const row of sorted) {
    const state = row.after?.["state"];
    if (row.action !== "negotiation.transition" || typeof state !== "string" || !isNegotiationState(state)) {
      continue;
    }
    const by =
      row.actor_type === "user"
        ? row.actor_id === null
          ? null
          : (names[row.actor_id] ?? null)
        : "APRON";
    entries[state] = { at: row.created_at, by };
  }
  return entries;
}

export type StepFacts = {
  negotiation: NegotiationDetail;
  /** The current round's approval, if one was requested. */
  approval: Approval | null;
  outMessage: Message | null;
  inMessage: Message | null;
  firewall: Firewall | null;
  /** The server lets this viewer approve the pending approval. */
  canDecide: boolean;
  entries: Entries;
  timezone: string | undefined;
};

export type ReplyKind = "accept" | "counter" | "decline";

export type StepCell = {
  key: HumanStep;
  label: string;
  state: StepState;
  title: string;
  detail: string | null;
};

const LABEL: Record<HumanStep, string> = {
  target: "Target",
  draft: "Draft",
  approve: "Approve",
  send: "Send",
  reply: "Reply",
  close: "Close",
};

/** The supplier's answer as one of the Reply step's three outcomes. */
export function replyKind(state: string, inMessage: Message | null): ReplyKind | null {
  if (state === "ACCEPT") return "accept";
  if (state === "COUNTER") return "counter";
  if (state === "REJECT") return "decline";
  const kind = inMessage?.classification?.["kind"];
  if (kind === "accept" || kind === "counter") return kind;
  return kind === "reject" ? "decline" : null;
}

/** The furthest step a negotiation reached, for drawing a closed one honestly. */
function reachedStep(facts: StepFacts): HumanStep | null {
  const { negotiation, approval, outMessage, inMessage } = facts;
  if (inMessage !== null) return "reply";
  if (outMessage?.sent_at) return "send";
  if (approval?.status === "approved" || approval?.status === "auto") return "approve";
  if (outMessage !== null) return "draft";
  return negotiation.target_price === null ? null : "target";
}

function counterPrice(message: Message | null): string | null {
  const price = message?.classification?.["counter_price"];
  return typeof price === "string" ? price : null;
}

/**
 * The six cells of the workspace strip: each step's state, what happened in words,
 * and who acted and when where the API has it. Pure, so each state can be tested.
 */
export function stepCells(facts: StepFacts): StepCell[] {
  const { negotiation, approval, outMessage, inMessage, firewall, canDecide, entries, timezone } = facts;
  const firewallOk = firewall?.ok ?? null;
  const state = isNegotiationState(negotiation.state) ? negotiation.state : "INITIATED";
  const states = negotiationSteps({
    state,
    approvalStatus: approval?.status ?? null,
    drafting: negotiation.drafting,
    draftHeld: Boolean(negotiation.draft_error) || firewallOk === false,
    reached: reachedStep(facts),
    closedOutcome: negotiation.closed_outcome,
  });
  const when = (value: string | null | undefined): string | null =>
    value ? formatTenantDateTime(value, timezone) : null;
  const stamp = (entry: Entry | undefined): string | null =>
    entry === undefined ? null : [entry.by, when(entry.at)].filter(Boolean).join(" · ");

  const target = {
    title:
      negotiation.target_price === null
        ? "Set a target"
        : `${formatPrice(negotiation.target_price)} ${negotiation.currency}`,
    detail: stamp(entries.TARGET_SET),
  };

  const blocked = firewall?.claims.filter((claim) => claim.status !== "ok").length ?? 0;
  const draft = negotiation.drafting
    ? { title: "APRON is writing it", detail: null }
    : negotiation.draft_error
      ? { title: "Drafting failed", detail: "try again" }
      : outMessage === null
        ? { title: "APRON writes it", detail: null }
        : firewallOk === false
          ? { title: "Numbers need a source", detail: `${String(blocked)} without one` }
          : {
              title: "APRON wrote it",
              detail: ["every number checked", when(entries.ASK_DRAFTED?.at)].filter(Boolean).join(" · "),
            };

  const approve =
    approval === null
      ? { title: "A person decides", detail: null }
      : approval.status === "pending"
        ? {
            title: canDecide ? "Waiting on you" : "Waiting on an approver",
            detail: `asked by ${approval.requested_by_name} · ${when(approval.created_at) ?? ""}`,
          }
        : approval.status === "auto"
          ? { title: "Policy approved it", detail: when(approval.decided_at ?? approval.created_at) }
          : approval.status === "approved"
            ? { title: `Approved by ${approval.decided_by_name ?? "an approver"}`, detail: when(approval.decided_at) }
            : approval.status === "rejected"
              ? { title: `Rejected by ${approval.decided_by_name ?? "an approver"}`, detail: approval.reason || null }
              : { title: "Cancelled", detail: null };

  const send = outMessage?.sent_at
    ? { title: "Sent from your mail", detail: when(outMessage.sent_at) }
    : { title: "From your mail", detail: "APRON never sends" };

  const counter = counterPrice(inMessage);
  const reply =
    state === "SENT"
      ? { title: "Waiting on the supplier", detail: null }
      : state === "SUPPLIER_RESPONSE"
        ? { title: "Confirm how APRON read it", detail: when(entries.SUPPLIER_RESPONSE?.at) }
        : state === "COUNTER"
          ? {
              title: counter === null ? "Countered" : `Countered at ${formatPrice(counter)}`,
              detail: when(entries.COUNTER?.at),
            }
          : state === "ACCEPT"
            ? { title: "Agreed", detail: when(entries.ACCEPT?.at) }
            : state === "REJECT"
              ? { title: "Declined", detail: when(entries.REJECT?.at) }
              : { title: "Supplier answers", detail: null };

  const close =
    state === "CLOSED"
      ? { title: negotiation.closed_outcome === "won" ? "Won" : "Lost", detail: when(negotiation.closed_at) }
      : { title: "Won or lost", detail: "won goes to Savings" };

  const cells = { target, draft, approve, send, reply, close };
  return HUMAN_STEPS.map((key, index) => ({
    key,
    label: LABEL[key],
    state: states[index] ?? "todo",
    ...cells[key],
  }));
}

const CELL: Record<StepState, { mark: string; label: string; box: string; word: string }> = {
  done: { mark: "✓", label: "text-ok", box: "", word: "done" },
  need: {
    mark: "●",
    label: "text-need",
    box: "bg-[#0f0c03] shadow-[inset_0_2px_0_var(--color-need)]",
    word: "needs a person",
  },
  current: {
    mark: "●",
    label: "text-work",
    box: "bg-[#030c10] shadow-[inset_0_2px_0_var(--color-work)]",
    word: "in progress",
  },
  failed: {
    mark: "!",
    label: "text-bad",
    box: "bg-[#0e0606] shadow-[inset_0_2px_0_var(--color-bad)]",
    word: "held",
  },
  skipped: { mark: "", label: "text-dim", box: "", word: "skipped" },
  todo: { mark: "", label: "text-dim", box: "", word: "not yet" },
};

const OUTCOMES: readonly ReplyKind[] = ["accept", "counter", "decline"];

/** The phone and list form: six segments and the step that is moving. */
export function StepTrackLine({ cells }: { cells: readonly StepCell[] }): ReactElement {
  const index = cells.findIndex((cell) => cell.state !== "done" && cell.state !== "skipped");
  const at = cells[index === -1 ? cells.length - 1 : index];
  const label = at === undefined ? "" : `${at.label}: ${at.title}`;
  return (
    <div className="mt-3 md:hidden">
      <StepTrack
        steps={cells.map((cell) => cell.state)}
        label={`Step ${String((index === -1 ? cells.length - 1 : index) + 1)} of 6, ${label}`}
        className="w-full"
      />
      <p className={`mt-1.5 text-xs ${at ? CELL[at.state].label : ""}`}>{label}</p>
    </div>
  );
}

/**
 * Target, Draft, Approve, Send, Reply, Close: done, current or upcoming, with who
 * acted and when. Reply shows accept, counter and decline side by side because they
 * are alternatives, not a sequence. Collapses to a track below md.
 */
export function StepStrip({ cells, reply }: { cells: readonly StepCell[]; reply: ReplyKind | null }): ReactElement {
  return (
    <>
      <ol
        aria-label="Negotiation steps"
        className="mt-4 hidden grid-cols-6 overflow-hidden rounded-[10px] border border-line md:grid"
      >
        {cells.map((cell) => {
          const look = CELL[cell.state];
          const live = cell.state === "need" || cell.state === "current" || cell.state === "failed";
          return (
            <li
              key={cell.key}
              data-testid={`step-${cell.key}`}
              data-state={cell.state}
              aria-current={live ? "step" : undefined}
              className={`min-w-0 border-r border-line px-3 py-2.5 transition-colors duration-200 last:border-r-0 ${look.box}`}
            >
              <div className={`flex items-center gap-1.5 text-[10.5px] ${look.label}`}>
                {look.mark ? <span aria-hidden="true">{look.mark}</span> : null}
                {cell.label}
                <span className="sr-only">, {look.word}</span>
              </div>
              <b
                className={`mt-0.5 block text-xs font-medium ${cell.state === "todo" || cell.state === "skipped" ? "text-mut" : ""}`}
              >
                {cell.title}
              </b>
              {cell.key === "reply" ? (
                <div aria-hidden="true" className="mt-1 flex flex-wrap gap-1">
                  {OUTCOMES.map((outcome) => (
                    <span
                      key={outcome}
                      data-chosen={outcome === reply ? "true" : undefined}
                      className={`rounded border px-1 text-[9.5px] ${outcome === reply ? "border-fg text-fg" : "border-[#2a2a2a] text-dim"}`}
                    >
                      {outcome}
                    </span>
                  ))}
                </div>
              ) : null}
              {cell.detail ? <small className="mt-0.5 block text-[10.5px] text-dim">{cell.detail}</small> : null}
            </li>
          );
        })}
      </ol>
      <StepTrackLine cells={cells} />
    </>
  );
}
