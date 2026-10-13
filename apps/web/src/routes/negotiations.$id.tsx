import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { createFileRoute, Link, useNavigate } from "@tanstack/react-router";
import { useEffect, useRef, useState } from "react";
import type { ReactElement, ReactNode } from "react";

import { isApiError, isNotFoundError } from "@/api/client";
import type { components } from "@/api/types";
import { NotFoundState } from "@/components/NotFoundState";
import { decisionAccess } from "@/components/approvals/ApprovalsTable";
import { DecisionButtons } from "@/components/approvals/DecisionButtons";
import { ActionsBar } from "@/components/negotiation/ActionsBar";
import { AuditList } from "@/components/negotiation/AuditList";
import { claimReasonText, parseFirewall } from "@/components/negotiation/ClaimMarks";
import { ClassifyReplyForm, type ClassifyReplyPayload } from "@/components/negotiation/ClassifyReplyForm";
import { DraftEditor } from "@/components/negotiation/DraftEditor";
import { FirewallTable } from "@/components/negotiation/FirewallTable";
import { PolicyChecks, policyChecks } from "@/components/negotiation/PolicyChecks";
import { negotiationAuditQuery, negotiationQuery } from "@/components/negotiation/queries";
import {
  Recommendation,
  preselectedAction,
  type ReassessResult,
} from "@/components/negotiation/Recommendation";
import { CounterFields, acceptedCopy } from "@/components/negotiation/ReplySummary";
import { riskSentence } from "@/components/negotiation/risk";
import { StepStrip, replyKind, stateEntries, stepCells } from "@/components/negotiation/StepStrip";
import { ReplyQuote, SupplierReplyPanel, readAs } from "@/components/negotiation/SupplierReplyPanel";
import { TargetForm, targetFieldErrors } from "@/components/negotiation/TargetForm";
import { buttonClass } from "@/components/ui/button";
import { ErrorState, Skeleton } from "@/components/ui/states";
import { StatusDot } from "@/components/ui/status";
import { apiClient } from "@/lib/apiClient";
import { useRole } from "@/lib/auth";
import { formatPrice } from "@/lib/format";
import {
  isNegotiationState,
  negotiationActions,
  type NegotiationActionId,
  type NegotiationActionSpec,
} from "@/lib/negotiationActions";
import { formatTenantDateTime, formatTenantDay, useTenantTimezone } from "@/lib/tenantTime";

type NegotiationDetail = components["schemas"]["NegotiationDetailOut"];
type NegotiationMessage = components["schemas"]["NegotiationMessageOut"];
type Approval = components["schemas"]["ApprovalOut"];
type Permission = components["schemas"]["Permission"];
type Principal = components["schemas"]["Principal"];
type RiskTier = components["schemas"]["RiskTier"];

const TIER_TAG: Record<RiskTier, string> = {
  low: "Low risk",
  medium: "Medium risk",
  high: "High risk",
  critical: "Critical risk",
};

const FABRICATED_SENTENCE =
  " Also, you charged us 0.61 in March, so this is also a correction.";

export const Route = createFileRoute("/negotiations/$id")({
  component: NegotiationWorkspacePage,
});

function errorTitle(error: unknown): string {
  if (isApiError(error)) return error.title;
  if (error instanceof Error && error.message.trim() !== "") {
    return error.message;
  }
  return "The negotiation could not be loaded";
}

/** The current round's latest message in one direction. */
function currentMessage(
  negotiation: NegotiationDetail,
  direction: "in" | "out",
): NegotiationMessage | null {
  return (
    negotiation.messages
      .filter((message) => message.direction === direction && message.round === negotiation.round)
      .at(-1) ?? null
  );
}

function counterPrice(message: NegotiationMessage | null): string | null {
  const price = message?.classification?.["counter_price"];
  return typeof price === "string" ? price : null;
}

/** "1.5% above your target" from the API's signed percent (#785): the sign is read, never computed. */
export function targetDistance(pct: string): string {
  if (/^-?0(\.0+)?$/.test(pct)) return "at your target";
  return pct.startsWith("-") ? `${pct.slice(1)}% below your target` : `${pct}% above your target`;
}

/** The bar under the draft or reply: a plain note, then the buttons that act on it. */
function ActionArea({ note, children }: { note: ReactNode; children: ReactNode }): ReactElement {
  return (
    <div className="mt-4 flex flex-col-reverse gap-3 border-t border-line pt-3.5 sm:flex-row sm:items-center sm:justify-between">
      <div className="text-center text-xs text-mut sm:text-left">{note}</div>
      {children}
    </div>
  );
}

function WorkspaceSkeleton(): ReactElement {
  return (
    <div role="status" aria-label="Loading negotiation" className="max-w-[1500px]">
      <Skeleton className="h-2.5 w-28" />
      <Skeleton className="mt-2.5 h-5 w-96 max-w-full" />
      <Skeleton className="mt-2 h-2.5 w-2/3" />
      <Skeleton className="mt-4 h-16 w-full" />
      <div className="mt-4 grid gap-4 lg:grid-cols-[1.25fr_1fr]">
        <Skeleton className="h-56 w-full" />
        <Skeleton className="h-56 w-full" />
      </div>
    </div>
  );
}

export function NegotiationWorkspacePage(): ReactElement {
  const timezone = useTenantTimezone();
  const { id } = Route.useParams();
  const navigate = useNavigate();
  const role = useRole();
  const queryClient = useQueryClient();
  const [mailto, setMailto] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [busy, setBusy] = useState<NegotiationActionId | null>(null);
  const [recommendation, setRecommendation] =
    useState<ReassessResult | null>(null);
  const [historyOpen, setHistoryOpen] = useState(false);
  const [editingTarget, setEditingTarget] = useState(false);
  const [notCounterOpen, setNotCounterOpen] = useState(false);
  // The buyer's pick for when an accepted counter's price starts; null until they change it.
  const [agreedFrom, setAgreedFrom] = useState<string | null>(null);
  // `busy` disables the buttons only after a re-render; a double click lands before it.
  const inFlight = useRef(false);

  useEffect(() => {
    document.title = "Negotiation · APRON";
  }, []);

  const negotiationResult = useQuery(negotiationQuery(id));
  // Only once the negotiation exists: a missing or malformed id would 422 the audit read.
  const auditQuery = useQuery({ ...negotiationAuditQuery(id), enabled: negotiationResult.data !== undefined });

  const replyReviewQuery = useQuery({
    queryKey: ["review", "open", "negotiation_message"],
    enabled: negotiationResult.data?.state === "SUPPLIER_RESPONSE",
    queryFn: async () => {
      const { data } = await apiClient.GET("/review", {
        params: {
          query: { status: "open", subject_type: "negotiation_message" },
        },
      });
      return data ?? [];
    },
  });

  // Same queries as /approvals, so a disabled decision gives the same reason there and here.
  const actorQuery = useQuery({
    queryKey: ["approval-principal"],
    queryFn: async (): Promise<Principal> => {
      const { data } = await apiClient.GET("/me");
      if (data === undefined) throw new Error("The API returned no principal");
      return data;
    },
    staleTime: 0,
  });

  const permissionsQuery = useQuery({
    queryKey: ["approval-permissions"],
    queryFn: async (): Promise<Permission[]> => {
      const { data } = await apiClient.GET("/me/permissions");
      if (data === undefined)
        throw new Error("The API returned no permissions");
      return data.permissions;
    },
    staleTime: 0,
  });

  function invalidate(): void {
    void queryClient.invalidateQueries({ queryKey: ["negotiation", id] });
    void queryClient.invalidateQueries({ queryKey: ["negotiations"] });
    void queryClient.invalidateQueries({ queryKey: ["approvals"] });
    void queryClient.invalidateQueries({ queryKey: ["review"] });
    void queryClient.invalidateQueries({ queryKey: ["activity-audit", "negotiation", id] });
  }

  function fail(error: unknown): void {
    setActionError(errorTitle(error));
    // A conflict means the negotiation moved on (another tab, a double submit): show where it is.
    invalidate();
  }

  const classifyMutation = useMutation({
    mutationFn: async ({
      itemId,
      payload,
    }: {
      itemId: string;
      payload: ClassifyReplyPayload;
    }) => {
      const { data } = await apiClient.POST("/review/{item_id}/resolve", {
        params: { path: { item_id: itemId } },
        body: payload,
      });
      if (data === undefined)
        throw new Error("The API returned no review item");
      return data;
    },
    onSuccess: invalidate,
    onError: fail,
  });

  const targetMutation = useMutation({
    mutationFn: async ({
      target,
      walkAway,
    }: {
      target: string;
      walkAway: string;
    }) => {
      const { data } = await apiClient.POST(
        "/negotiations/{negotiation_id}/target",
        {
          params: { path: { negotiation_id: id } },
          body: { target_price: target, walk_away_price: walkAway },
        },
      );
      if (data === undefined)
        throw new Error("The API returned no negotiation");
      return data;
    },
    onSuccess: invalidate,
    onError: fail,
  });

  const draftMutation = useMutation({
    mutationFn: async () => {
      const { data } = await apiClient.POST(
        "/negotiations/{negotiation_id}/draft",
        {
          params: { path: { negotiation_id: id } },
        },
      );
      if (data === undefined) throw new Error("The API returned no negotiation");
      return data;
    },
    onSuccess: invalidate,
    onError: fail,
  });

  const editMutation = useMutation({
    mutationFn: async (body: string) => {
      const { data } = await apiClient.PUT(
        "/negotiations/{negotiation_id}/draft",
        {
          params: { path: { negotiation_id: id } },
          body: { body },
        },
      );
      if (data === undefined) throw new Error("The API returned no draft");
      return data;
    },
    onSuccess: invalidate,
    onError: fail,
  });

  const submitMutation = useMutation({
    mutationFn: async () => {
      const { data } = await apiClient.POST(
        "/negotiations/{negotiation_id}/submit",
        {
          params: { path: { negotiation_id: id } },
        },
      );
      if (data === undefined) throw new Error("The API returned no approval");
      return data;
    },
    onSuccess: invalidate,
    onError: fail,
  });

  const decisionMutation = useMutation({
    mutationFn: async ({
      approval,
      action,
      note,
    }: {
      approval: Approval;
      action: "approve" | "reject";
      note?: string;
    }): Promise<Approval> => {
      if (action === "approve") {
        const { data } = await apiClient.POST(
          "/approvals/{approval_id}/approve",
          {
            params: { path: { approval_id: approval.id } },
          },
        );
        if (data === undefined) throw new Error("The API returned no approval");
        return data;
      }
      const { data } = await apiClient.POST("/approvals/{approval_id}/reject", {
        params: { path: { approval_id: approval.id } },
        body: { reason: note ?? "" },
      });
      if (data === undefined) throw new Error("The API returned no approval");
      return data;
    },
    onSuccess: invalidate,
    onError: fail,
  });

  const sendMutation = useMutation({
    mutationFn: async () => {
      const { data } = await apiClient.POST(
        "/negotiations/{negotiation_id}/send",
        {
          params: { path: { negotiation_id: id } },
        },
      );
      if (data === undefined)
        throw new Error("The API returned no send result");
      return data;
    },
    onSuccess: (data) => {
      setMailto(data.mailto);
      invalidate();
      // The only send path: the buyer's own mail app opens the draft (golden rule 3).
      window.location.assign(data.mailto);
    },
    onError: fail,
  });

  const markSentMutation = useMutation({
    mutationFn: async () => {
      const { data } = await apiClient.POST(
        "/negotiations/{negotiation_id}/mark-sent",
        {
          params: { path: { negotiation_id: id } },
          body: {},
        },
      );
      if (data === undefined)
        throw new Error("The API returned no negotiation");
      return data;
    },
    onSuccess: () => {
      setMailto(null);
      invalidate();
    },
    onError: fail,
  });

  const reassessMutation = useMutation({
    mutationFn: async () => {
      const { data } = await apiClient.POST(
        "/negotiations/{negotiation_id}/reassess",
        {
          params: { path: { negotiation_id: id } },
        },
      );
      if (data === undefined)
        throw new Error("The API returned no recommendation");
      return data;
    },
    onSuccess: (data) => {
      setRecommendation(data);
      invalidate();
    },
    onError: fail,
  });

  const acceptCounterMutation = useMutation({
    mutationFn: async (startsOn: string | null) => {
      const { data } = await apiClient.POST(
        "/negotiations/{negotiation_id}/accept-counter",
        {
          params: { path: { negotiation_id: id } },
          body: startsOn === null ? {} : { agreed_from: startsOn },
        },
      );
      if (data === undefined)
        throw new Error("The API returned no negotiation");
      return data;
    },
    onSuccess: invalidate,
    onError: fail,
  });

  const reclassifyMutation = useMutation({
    mutationFn: async (payload: ClassifyReplyPayload) => {
      if (payload.kind === "other") throw new Error("Pick accept, counter or decline");
      const { data } = await apiClient.POST(
        "/negotiations/{negotiation_id}/reclassify",
        {
          params: { path: { negotiation_id: id } },
          body: { kind: payload.kind, counter_price: payload.counter_price ?? null },
        },
      );
      if (data === undefined)
        throw new Error("The API returned no negotiation");
      return data;
    },
    onSuccess: () => {
      setNotCounterOpen(false);
      invalidate();
    },
    onError: fail,
  });

  const closeMutation = useMutation({
    mutationFn: async (outcome: "won" | "lost") => {
      const { data } = await apiClient.POST(
        "/negotiations/{negotiation_id}/close",
        {
          params: { path: { negotiation_id: id } },
          body: { outcome },
        },
      );
      if (data === undefined)
        throw new Error("The API returned no negotiation");
      return data;
    },
    onSuccess: invalidate,
    onError: fail,
  });

  if (negotiationResult.isPending) return <WorkspaceSkeleton />;
  if (negotiationResult.isError && negotiationResult.data === undefined) {
    if (isNotFoundError(negotiationResult.error)) {
      return (
        <NotFoundState
          noun="negotiation"
          backHref="/negotiations"
          backLabel="Back to negotiations"
        />
      );
    }
    return (
      <ErrorState
        message={errorTitle(negotiationResult.error)}
        onRetry={() => {
          void negotiationResult.refetch();
        }}
      />
    );
  }

  const negotiation = negotiationResult.data;
  const state = isNegotiationState(negotiation.state)
    ? negotiation.state
    : "INITIATED";
  const outMessage = currentMessage(negotiation, "out");
  const inMessage = currentMessage(negotiation, "in");
  const firewall = parseFirewall(outMessage);
  const claims = firewall?.claims ?? [];
  const replyReviewItem =
    inMessage === null
      ? null
      : ((replyReviewQuery.data ?? []).find(
          (item) =>
            item.subject_id === inMessage.id &&
            item.reason === "reply_classification",
        ) ?? null);
  const relevantApproval =
    outMessage === null
      ? null
      : (negotiation.approvals
          .filter((approval) => approval.subject_id === outMessage.id)
          .at(-1) ?? null);
  const held = claims.filter((claim) => claim.status !== "ok");
  const unsourced = held.length;
  const firewallReasons = held.flatMap((claim) => {
    const reason = claimReasonText(claim.reason);
    return reason === undefined ? [] : [`${claim.text}: ${reason}`];
  });
  const access =
    relevantApproval === null
      ? null
      : decisionAccess(relevantApproval, actorQuery.data, permissionsQuery.data ?? []);

  const specs = negotiationActions({
    state,
    role: role ?? "buyer",
    allowedActions: relevantApproval?.allowed_actions ?? [],
    ...(access?.reason === undefined ? {} : { decisionBlockedReason: access.reason }),
    firewallOk: firewall?.ok ?? null,
    firewallReasons,
    approvalStatus: relevantApproval?.status ?? null,
    simulationEnabled: import.meta.env.DEV,
    sendPrepared: mailto !== null,
    drafting: negotiation.drafting,
  });
  const decisionSpecs = specs.filter((spec) => spec.id === "approve" || spec.id === "reject");
  const otherSpecs = specs.filter((spec) => spec.id !== "approve" && spec.id !== "reject");

  // Names the API already gave us, so the steps can say who acted.
  const names: Record<string, string> = {};
  if (negotiation.owner_name) names[negotiation.owner_user_id] = negotiation.owner_name;
  for (const approval of negotiation.approvals) {
    names[approval.requested_by] = approval.requested_by_name;
    if (approval.decided_by && approval.decided_by_name) {
      names[approval.decided_by] = approval.decided_by_name;
    }
  }
  const entries = stateEntries(auditQuery.data?.items ?? [], names);
  const cells = stepCells({
    negotiation,
    approval: relevantApproval,
    outMessage,
    inMessage,
    firewall,
    canDecide: relevantApproval?.allowed_actions.includes("approve") ?? false,
    entries,
    timezone,
  });
  const targetEntry = entries.TARGET_SET;
  const targetSource =
    targetEntry === undefined
      ? undefined
      : `set${targetEntry.by ? ` by ${targetEntry.by}` : ""}, ${formatTenantDateTime(targetEntry.at, timezone)}`;
  const risk = riskSentence({
    tier: relevantApproval?.risk_tier ?? null,
    reasons: relevantApproval?.why_this_tier ?? [],
    maxConcessionPct: negotiation.policy_summary.max_concession_pct,
    auto: relevantApproval?.status === "auto",
  });
  const counter = counterPrice(inMessage);
  const supplierName = negotiation.supplier_name ?? "the supplier";
  // Accepting a counter waits on its own approval (#785); its subject is the supplier's reply.
  const acceptApproval =
    inMessage === null
      ? null
      : (negotiation.approvals
          .filter((approval) => approval.subject_id === inMessage.id && approval.action === "accept_counter")
          .at(-1) ?? null);
  const pendingAccept = acceptApproval?.status === "pending" ? acceptApproval : null;
  const acceptAccess =
    pendingAccept === null ? null : decisionAccess(pendingAccept, actorQuery.data, permissionsQuery.data ?? []);
  const startsOn = agreedFrom ?? pendingAccept?.agreed_from ?? negotiation.counter?.agreed_from_default ?? null;
  // The approval a person decides here, for the phone's risk tag.
  const pendingApproval =
    state === "WAITING_APPROVAL" && relevantApproval?.status === "pending" ? relevantApproval : pendingAccept;
  const acceptLabel =
    negotiation.counter === null
      ? counter === null
        ? undefined
        : `Accept ${formatPrice(counter)}`
      : pendingAccept !== null
        ? "Change start date"
        : `Accept ${formatPrice(negotiation.counter.price)}${negotiation.counter.accept_needs_approval ? ", needs approval" : ""}`;

  function runAction(actionId: NegotiationActionId): void {
    if (inFlight.current) return;
    inFlight.current = true;
    setActionError(null);
    setBusy(actionId);
    const done = (): void => {
      inFlight.current = false;
      setBusy(null);
    };
    switch (actionId) {
      case "draft":
        draftMutation.mutate(undefined, { onSettled: done });
        break;
      case "submit":
        submitMutation.mutate(undefined, { onSettled: done });
        break;
      case "try_fabricated_number":
        editMutation.mutate((outMessage?.body ?? "") + FABRICATED_SENTENCE, {
          onSettled: done,
        });
        break;
      case "remove_unsourced_claim":
        editMutation.mutate(
          (outMessage?.body ?? "").replace(FABRICATED_SENTENCE, ""),
          { onSettled: done },
        );
        break;
      case "copy_mailto":
        sendMutation.mutate(undefined, { onSettled: done });
        break;
      case "mark_sent":
        markSentMutation.mutate(undefined, { onSettled: done });
        break;
      case "reassess":
        reassessMutation.mutate(undefined, { onSettled: done });
        break;
      case "accept_counter":
        acceptCounterMutation.mutate(startsOn, { onSettled: done });
        break;
      case "edit_target":
        setEditingTarget((open) => !open);
        done();
        break;
      case "close_won":
        closeMutation.mutate("won", { onSettled: done });
        break;
      case "close_lost":
        closeMutation.mutate("lost", { onSettled: done });
        break;
      case "open_savings":
        void navigate({ to: "/savings" });
        done();
        break;
      case "set_target":
      case "approve":
      case "reject":
        // The target form and the decision buttons carry these.
        done();
        break;
    }
  }

  const actions = (
    list: readonly NegotiationActionSpec[],
    labels?: Partial<Record<NegotiationActionId, string>>,
  ): ReactElement => (
    <ActionsBar
      specs={list}
      busy={busy}
      preselected={preselectedAction(recommendation)}
      {...(labels === undefined ? {} : { labels })}
      onAction={runAction}
    />
  );

  const draftView =
    outMessage !== null &&
    (state === "ASK_DRAFTED" || state === "WAITING_APPROVAL" || state === "SENT") ? (
      <div className="mt-4 grid gap-4 lg:grid-cols-[1.25fr_1fr]">
        <DraftEditor
          body={outMessage.body}
          claims={claims}
          editable={state === "ASK_DRAFTED"}
          supplierId={negotiation.supplier_id}
          subject={negotiation.email_subject}
          busy={editMutation.isPending}
          onSave={(body) => {
            setActionError(null);
            editMutation.mutate(body);
          }}
        />
        <div className="grid content-start gap-2.5">
          <FirewallTable
            claims={claims}
            timezone={timezone}
            {...(targetSource === undefined ? {} : { targetSource })}
          />
          <PolicyChecks
            checks={policyChecks({
              summary: negotiation.policy_summary,
              policyResult: relevantApproval?.policy_result ?? null,
              claims,
            })}
          />
        </div>
      </div>
    ) : null;

  return (
    <section aria-labelledby="negotiation-heading" className="max-w-[1500px] animate-fade">
      <div className="flex items-center justify-between gap-3 text-[11px] text-dim">
        {/* A phone opens this from Home's Decide card, so its way back is Home (#799). */}
        <Link className="text-mut hover:text-fg sm:hidden" to="/">
          ‹ Home
        </Link>
        <p className="hidden sm:block">
          <Link className="hover:text-fg" to="/negotiations">
            Negotiate
          </Link>
          {" · "}Round {negotiation.round}
        </p>
        {pendingApproval === null ? null : (
          <StatusDot tone="need" className="sm:hidden">
            {TIER_TAG[pendingApproval.risk_tier]}
          </StatusDot>
        )}
      </div>
      <div className="mt-1 flex items-start justify-between gap-3">
        <div className="min-w-0">
          <h1 id="negotiation-heading" className="text-lg font-semibold">
            {negotiation.supplier_name ?? "Unknown supplier"}
            {" · "}
            {negotiation.item_name ?? "unknown item"}
          </h1>
          <p className="mt-0.5 text-xs text-mut">
            Owner {negotiation.owner_name ?? "not assigned"} · {risk}
          </p>
        </div>
        <button
          type="button"
          className={buttonClass("secondary", "sm")}
          aria-expanded={historyOpen}
          aria-controls="negotiation-history"
          onClick={() => {
            setHistoryOpen((open) => !open);
          }}
        >
          History
        </button>
      </div>
      {/* The stored state, for tests and support; the steps below say it in words. */}
      <span hidden data-testid="state-current">
        {state}
      </span>
      {historyOpen ? (
        <div id="negotiation-history" className="mt-3 animate-fade rounded-[9px] border border-line px-3 py-2.5">
          <AuditList negotiationId={negotiation.id} />
        </div>
      ) : null}

      <StepStrip cells={cells} reply={replyKind(state, inMessage)} />

      {negotiationResult.isError ? (
        <ErrorState
          message={errorTitle(negotiationResult.error)}
          stale
          onRetry={() => {
            void negotiationResult.refetch();
          }}
        />
      ) : null}
      {actionError ? (
        <p role="alert" className="mt-3 text-xs text-bad">
          {actionError}
        </p>
      ) : null}
      {negotiation.drafting ? (
        <p role="status" data-testid="drafting" className="mt-3 text-xs text-work">
          APRON is writing the ask from your target and the quotes on file. It appears here when it is ready.
        </p>
      ) : null}
      {negotiation.draft_error ? (
        <p role="alert" data-testid="draft-error" className="mt-3 text-xs text-bad">
          {negotiation.draft_error}
        </p>
      ) : null}

      {state === "INITIATED" ? (
        <div className="mt-5 max-w-xl">
          <dl className="grid grid-cols-3 gap-4 rounded-[9px] border border-line px-3 py-2.5 text-xs">
            <div>
              <dt className="text-dim">You pay now</dt>
              <dd className="mt-1">{formatPrice(negotiation.baseline_price)}</dd>
            </div>
            <div>
              <dt className="text-dim">{supplierName} quoted</dt>
              <dd className="mt-1">{formatPrice(negotiation.reference_price)}</dd>
            </div>
            <div>
              <dt className="text-dim">Lowest ask policy allows</dt>
              <dd className="mt-1">
                {formatPrice(negotiation.policy_floor)} {negotiation.currency}
              </dd>
            </div>
          </dl>
          <TargetForm
            disabled={targetMutation.isPending}
            errors={targetFieldErrors(targetMutation.error)}
            onSubmit={(target, walkAway) => {
              setActionError(null);
              targetMutation.mutate({ target, walkAway });
            }}
          />
        </div>
      ) : null}

      {state === "TARGET_SET" ? (
        <div className="mt-5">
          <dl className="grid max-w-2xl grid-cols-2 gap-4 rounded-[9px] border border-line px-3 py-2.5 text-xs sm:grid-cols-4">
            <div>
              <dt className="text-dim">Target</dt>
              <dd className="mt-1">{formatPrice(negotiation.target_price)}</dd>
            </div>
            <div>
              <dt className="text-dim">Walk-away</dt>
              <dd className="mt-1">{formatPrice(negotiation.walk_away_price)}</dd>
            </div>
            <div>
              <dt className="text-dim">Policy floor</dt>
              <dd className="mt-1">{formatPrice(negotiation.policy_floor)}</dd>
            </div>
            <div>
              <dt className="text-dim">Currency</dt>
              <dd className="mt-1">{negotiation.currency}</dd>
            </div>
          </dl>
          <ActionArea note="APRON writes the email from your target and the quotes on file. Nothing goes to the supplier.">
            {actions(specs)}
          </ActionArea>
          {recommendation !== null ? <Recommendation result={recommendation} /> : null}
        </div>
      ) : null}

      {draftView}

      {state === "ASK_DRAFTED" && outMessage !== null ? (
        <ActionArea
          note={
            relevantApproval?.status === "rejected" ? (
              <span className="text-bad">
                Rejected by {relevantApproval.decided_by_name ?? "an approver"}
                {relevantApproval.reason ? `: ${relevantApproval.reason}` : ""}. Edit the draft and submit it again.
              </span>
            ) : firewall?.ok === false ? (
              <span className="text-bad">
                {unsourced === 1 ? "1 number has" : `${String(unsourced)} numbers have`} no source. Remove
                it or edit the draft before submitting.
              </span>
            ) : (
              "Submitting sends it to an approver. Nothing goes to the supplier yet."
            )
          }
        >
          {actions(otherSpecs)}
        </ActionArea>
      ) : null}

      {state === "WAITING_APPROVAL" && decisionSpecs.length > 0 && relevantApproval !== null ? (
        <>
          <ActionArea note="After approval it opens in your mail app for you to send. APRON never sends email.">
            {/* Edit target · Reject with reason · Approve, the mock's approval bar (#799). */}
            <div className="grid w-full gap-2 sm:flex sm:w-auto sm:items-start">
              {actions(otherSpecs)}
              <DecisionButtons
                approval={relevantApproval}
                allowedActions={decisionSpecs.flatMap((spec) =>
                  spec.disabled || (spec.id !== "approve" && spec.id !== "reject") ? [] : [spec.id],
                )}
                {...(decisionSpecs[0]?.reason === undefined ? {} : { disabledReason: decisionSpecs[0].reason })}
                busy={decisionMutation.isPending}
                onDecision={(action, note) => {
                  setActionError(null);
                  decisionMutation.mutate({
                    approval: relevantApproval,
                    action,
                    ...(note === undefined ? {} : { note }),
                  });
                }}
              />
            </div>
          </ActionArea>
          {editingTarget ? (
            <section aria-label="Edit target" className="mt-3 max-w-xl animate-rise rounded-xl border border-line px-4 py-3.5">
              <p className="text-xs text-mut">
                A new target withdraws this approval request and goes back to drafting. The round, this draft and
                the request stay in the history.
              </p>
              <TargetForm
                initial={{
                  target: negotiation.target_price === null ? "" : formatPrice(negotiation.target_price),
                  walkAway: negotiation.walk_away_price === null ? "" : formatPrice(negotiation.walk_away_price),
                }}
                submitLabel="Save target"
                disabled={targetMutation.isPending}
                errors={targetFieldErrors(targetMutation.error)}
                onCancel={() => {
                  setEditingTarget(false);
                }}
                onSubmit={(target, walkAway) => {
                  setActionError(null);
                  targetMutation.mutate(
                    { target, walkAway },
                    {
                      onSuccess: () => {
                        setEditingTarget(false);
                      },
                    },
                  );
                }}
              />
            </section>
          ) : null}
        </>
      ) : null}

      {state === "WAITING_APPROVAL" && decisionSpecs.length === 0 && relevantApproval !== null ? (
        <section
          aria-label="Send it yourself"
          className="mt-4 max-w-xl animate-rise rounded-xl border border-line px-4 py-3.5 text-[12.5px]"
        >
          <div className="mb-2.5 flex justify-between gap-3 font-mono text-[11px] text-dim">
            <h2 className="font-medium text-fg">After approval · send it yourself</h2>
            <span>mailto only</span>
          </div>
          <p>
            {relevantApproval.status === "auto"
              ? "Policy approved it"
              : `Approved by ${relevantApproval.decided_by_name ?? "an approver"}`}
            {relevantApproval.decided_at
              ? ` at ${formatTenantDateTime(relevantApproval.decided_at, timezone)}`
              : ""}
            .
          </p>
          <div className="mt-2.5 flex flex-wrap items-start gap-2">
            {/* Once prepared, the draft is a real mailto link the buyer can open again. */}
            {mailto !== null && otherSpecs.some((spec) => spec.id === "copy_mailto") ? (
              <a className={buttonClass("primary")} href={mailto}>
                Open in mail app
              </a>
            ) : null}
            <ActionsBar
              specs={mailto === null ? otherSpecs : otherSpecs.filter((spec) => spec.id !== "copy_mailto")}
              busy={busy}
              onAction={runAction}
            />
          </div>
          <p className="mt-2 text-[11px] text-dim">
            The draft opens with {supplierName}&apos;s address and the text filled in. APRON never sends email.
          </p>
        </section>
      ) : null}

      {state === "SENT" && outMessage !== null ? (
        <p className="mt-4 border-t border-line pt-3.5 text-xs">
          <StatusDot tone="work">
            Sent{outMessage.sent_at ? ` ${formatTenantDateTime(outMessage.sent_at, timezone)}` : ""}. Waiting for{" "}
            {supplierName} to reply; APRON reads the reply when it arrives.
          </StatusDot>
        </p>
      ) : null}

      {state === "SUPPLIER_RESPONSE" ? (
        <div className="mt-4 max-w-2xl">
          <SupplierReplyPanel
            message={inMessage}
            reviewItemId={replyReviewItem?.id ?? null}
            disabled={classifyMutation.isPending}
            onClassify={(payload) => {
              if (replyReviewItem === null) return;
              setActionError(null);
              classifyMutation.mutate({ itemId: replyReviewItem.id, payload });
            }}
          />
        </div>
      ) : null}

      {state === "COUNTER" ? (
        <div className="mt-4 max-w-2xl">
          {inMessage === null ? null : (
            <ReplyQuote message={inMessage} heading="Supplier replied · counter">
              <p className="mt-2">
                Read as{" "}
                <b className="font-semibold">
                  {negotiation.counter === null
                    ? readAs(inMessage.classification ?? { kind: "counter" })
                    : `a counter at ${formatPrice(negotiation.counter.price)}/unit`}
                </b>
                {negotiation.counter?.pct_from_target == null
                  ? ""
                  : `, ${targetDistance(negotiation.counter.pct_from_target)}`}
                .{" "}
                <button
                  type="button"
                  className="text-fg underline decoration-dim underline-offset-2"
                  aria-expanded={notCounterOpen}
                  onClick={() => {
                    setNotCounterOpen((open) => !open);
                  }}
                >
                  Not a counter?
                </button>
              </p>
              {notCounterOpen ? (
                <div className="mt-2.5">
                  <p className="mb-1.5 text-xs text-need">How should APRON read it?</p>
                  <ClassifyReplyForm
                    idPrefix={`reclassify-${inMessage.id}`}
                    withOther={false}
                    disabled={reclassifyMutation.isPending}
                    onClassify={(payload) => {
                      setActionError(null);
                      reclassifyMutation.mutate(payload);
                    }}
                  />
                </div>
              ) : null}
              <CounterFields classification={inMessage.classification} />
            </ReplyQuote>
          )}
          {pendingAccept !== null ? (
            <ActionArea
              note={
                <StatusDot tone="need">
                  Accept {formatPrice(negotiation.counter?.price ?? counter)}/unit
                  {pendingAccept.agreed_from ? ` from ${formatTenantDay(pendingAccept.agreed_from, timezone)}` : ""}{" "}
                  waits on {pendingAccept.allowed_actions.length > 0 ? "you" : "an approver"}.
                </StatusDot>
              }
            >
              <DecisionButtons
                approval={pendingAccept}
                allowedActions={acceptAccess?.actions ?? []}
                {...(acceptAccess?.reason === undefined ? {} : { disabledReason: acceptAccess.reason })}
                busy={decisionMutation.isPending}
                onDecision={(action, note) => {
                  setActionError(null);
                  decisionMutation.mutate({
                    approval: pendingAccept,
                    action,
                    ...(note === undefined ? {} : { note }),
                  });
                }}
              />
            </ActionArea>
          ) : acceptApproval?.status === "rejected" ? (
            <p className="mt-3 text-xs text-bad">
              Accepting was rejected by {acceptApproval.decided_by_name ?? "an approver"}
              {acceptApproval.reason ? `: ${acceptApproval.reason}` : ""}. Ask again, accept from another date or
              close it.
            </p>
          ) : null}
          <div className="mt-3 flex flex-wrap items-end gap-3">
            {startsOn === null ? null : (
              <label className="grid gap-1 text-[11px] text-mut">
                Agreed from
                <input
                  type="date"
                  aria-label="Agreed from"
                  className="rounded-md border border-line bg-bg px-2 py-1 text-xs text-fg [color-scheme:dark]"
                  value={startsOn}
                  onChange={(event) => {
                    setAgreedFrom(event.target.value === "" ? null : event.target.value);
                  }}
                />
              </label>
            )}
            {actions(specs, acceptLabel === undefined ? undefined : { accept_counter: acceptLabel })}
          </div>
          {recommendation !== null ? <Recommendation result={recommendation} /> : null}
        </div>
      ) : null}

      {state === "ACCEPT" ? (
        <div className="mt-4 max-w-2xl">
          {inMessage === null ? null : (
            <ReplyQuote message={inMessage} heading="Supplier replied · agreed">
              <p className="mt-2 text-ok">
                {negotiation.agreed_from === null || negotiation.agreed_from === undefined
                  ? acceptedCopy(inMessage.classification, negotiation.target_price)
                  : `Agreed ${formatPrice(negotiation.target_price)}/unit from ${formatTenantDay(negotiation.agreed_from, timezone)}`}
              </p>
            </ReplyQuote>
          )}
          <ActionArea note="Closing as won records the saving as Agreed.">{actions(specs)}</ActionArea>
        </div>
      ) : null}

      {state === "REJECT" ? (
        <div className="mt-4 max-w-2xl">
          {inMessage === null ? null : (
            <ReplyQuote message={inMessage} heading="Supplier replied · declined">
              <p className="mt-2">{supplierName} said no to this ask.</p>
            </ReplyQuote>
          )}
          <ActionArea note="Closing as lost cancels the saving this ask was chasing.">{actions(specs)}</ActionArea>
        </div>
      ) : null}

      {state === "CLOSED" ? (
        <section
          aria-label="Closed"
          className="mt-4 max-w-xl animate-rise rounded-xl border border-line px-4 py-3.5 text-[12.5px]"
        >
          {negotiation.closed_outcome === "won" ? (
            <>
              <p>
                <StatusDot tone="ok">
                  {counter === null
                    ? "Won"
                    : `Agreed ${formatPrice(counter)} ${negotiation.currency}/unit`}
                  {negotiation.agreed_from ? ` from ${formatTenantDay(negotiation.agreed_from, timezone)}` : ""}
                  {negotiation.closed_at ? `, closed ${formatTenantDateTime(negotiation.closed_at, timezone)}` : ""}
                </StatusDot>
              </p>
              <p className="mt-1.5 text-mut">
                Savings counts it as Agreed now and as Realized only when invoices show the new price. If an
                invoice comes in higher, it appears in Check.
              </p>
            </>
          ) : (
            <p className="text-mut">
              Closed lost
              {negotiation.closed_at ? ` on ${formatTenantDateTime(negotiation.closed_at, timezone)}` : ""}. Its
              saving no longer counts.
            </p>
          )}
          <div className="mt-2.5">{actions(specs)}</div>
        </section>
      ) : null}
    </section>
  );
}
