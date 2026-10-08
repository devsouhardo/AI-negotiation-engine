import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { createFileRoute } from "@tanstack/react-router";
import { useEffect, useRef, useState } from "react";
import type { ReactElement } from "react";

import { isApiError, isNotFoundError } from "@/api/client";
import type { components } from "@/api/types";
import { NotFoundState } from "@/components/NotFoundState";
import { ActionsBar } from "@/components/negotiation/ActionsBar";
import { AuditList } from "@/components/negotiation/AuditList";
import type { FirewallClaim } from "@/components/negotiation/ClaimMarks";
import { DraftEditor } from "@/components/negotiation/DraftEditor";
import { FirewallTable } from "@/components/negotiation/FirewallTable";
import {
  Recommendation,
  preselectedAction,
  type ReassessResult,
} from "@/components/negotiation/Recommendation";
import { PolicyLine } from "@/components/negotiation/PolicyLine";
import { Stepper } from "@/components/negotiation/Stepper";
import type { ClassifyReplyPayload } from "@/components/negotiation/ClassifyReplyForm";
import { SupplierReplyPanel } from "@/components/negotiation/SupplierReplyPanel";
import { CounterFields, acceptedCopy } from "@/components/negotiation/ReplySummary";
import {
  TargetForm,
  targetFieldErrors,
} from "@/components/negotiation/TargetForm";
import { decisionAccess } from "@/components/approvals/ApprovalsTable";
import { DecisionButtons } from "@/components/approvals/DecisionButtons";
import { apiClient } from "@/lib/apiClient";
import { useRole } from "@/lib/auth";
import { formatPrice } from "@/lib/format";
import {
  isNegotiationState,
  negotiationActions,
  type NegotiationActionId,
} from "@/lib/negotiationActions";
import { formatTenantDateTime, useTenantTimezone } from "@/lib/tenantTime";

type NegotiationDetail = components["schemas"]["NegotiationDetailOut"];
type NegotiationMessage = components["schemas"]["NegotiationMessageOut"];
type Approval = components["schemas"]["ApprovalOut"];
type Permission = components["schemas"]["Permission"];
type Principal = components["schemas"]["Principal"];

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

function riskClass(risk: string | null): string {
  if (risk === "low") return "border-ok text-ok";
  if (risk === "medium") return "border-warn text-warn";
  if (risk === "high" || risk === "critical") return "border-bad text-bad";
  return "border-line text-dim";
}

function parseFirewall(
  message: NegotiationMessage | null,
): { ok: boolean; claims: FirewallClaim[] } | null {
  if (message?.firewall_result == null) return null;
  const raw = message.firewall_result as { ok?: unknown; claims?: unknown };
  const ok = raw.ok === true;
  const claims = Array.isArray(raw.claims)
    ? raw.claims.filter(
        (claim): claim is FirewallClaim =>
          typeof claim === "object" &&
          claim !== null &&
          typeof (claim as { text?: unknown }).text === "string" &&
          typeof (claim as { status?: unknown }).status === "string",
      )
    : [];
  return { ok, claims };
}

function currentOutMessage(
  negotiation: NegotiationDetail,
): NegotiationMessage | null {
  const candidates = negotiation.messages.filter(
    (message) =>
      message.direction === "out" && message.round === negotiation.round,
  );
  return candidates.at(-1) ?? null;
}

function currentInMessage(
  negotiation: NegotiationDetail,
): NegotiationMessage | null {
  const candidates = negotiation.messages.filter(
    (message) =>
      message.direction === "in" && message.round === negotiation.round,
  );
  return candidates.at(-1) ?? null;
}

export function NegotiationWorkspacePage(): ReactElement {
  const timezone = useTenantTimezone();
  const { id } = Route.useParams();
  const role = useRole();
  const queryClient = useQueryClient();
  const [mailto, setMailto] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [busy, setBusy] = useState<NegotiationActionId | null>(null);
  const [recommendation, setRecommendation] =
    useState<ReassessResult | null>(null);
  // `busy` disables the buttons only after a re-render; a double click lands before it.
  const inFlight = useRef(false);

  useEffect(() => {
    document.title = "Negotiation · APRON";
  }, []);

  const negotiationQuery = useQuery({
    queryKey: ["negotiation", id],
    queryFn: async (): Promise<NegotiationDetail> => {
      const { data } = await apiClient.GET("/negotiations/{negotiation_id}", {
        params: { path: { negotiation_id: id } },
      });
      if (data === undefined)
        throw new Error("The API returned no negotiation");
      return data;
    },
    staleTime: 0,
    refetchOnWindowFocus: true,
    // The draft_ask job writes the ask after POST /draft answers (#754).
    refetchInterval: (query) => (query.state.data?.drafting ? 2000 : false),
  });

  const replyReviewQuery = useQuery({
    queryKey: ["review", "open", "negotiation_message"],
    enabled: negotiationQuery.data?.state === "SUPPLIER_RESPONSE",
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
    void queryClient.invalidateQueries({ queryKey: ["review"] });
    void queryClient.invalidateQueries({ queryKey: ["activity-audit", "negotiation", id] });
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

  function fail(error: unknown): void {
    setActionError(errorTitle(error));
    // A conflict means the negotiation moved on (another tab, a double submit): show where it is.
    invalidate();
  }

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
    mutationFn: async () => {
      const { data } = await apiClient.POST(
        "/negotiations/{negotiation_id}/accept-counter",
        { params: { path: { negotiation_id: id } } },
      );
      if (data === undefined)
        throw new Error("The API returned no negotiation");
      return data;
    },
    onSuccess: invalidate,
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

  if (negotiationQuery.isPending) {
    return <p className="text-xs text-mut">Loading negotiation</p>;
  }
  if (negotiationQuery.isError) {
    if (isNotFoundError(negotiationQuery.error)) {
      return (
        <NotFoundState
          noun="negotiation"
          backHref="/negotiations"
          backLabel="Back to negotiations"
        />
      );
    }
    return (
      <p role="alert" className="text-xs text-bad">
        {errorTitle(negotiationQuery.error)}
      </p>
    );
  }

  const negotiation = negotiationQuery.data;
  const state = isNegotiationState(negotiation.state)
    ? negotiation.state
    : "INITIATED";
  const outMessage = currentOutMessage(negotiation);
  const inMessage = currentInMessage(negotiation);
  const firewall = parseFirewall(outMessage);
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
  const firewallReasons = (firewall?.claims ?? [])
    .filter((claim) => claim.status !== "ok")
    .map((claim) => claim.reason)
    .filter((reason): reason is string => Boolean(reason));
  const simulationEnabled = import.meta.env.DEV;

  function decisionReason(approval: Approval): { disabledReason?: string } {
    const { reason } = decisionAccess(
      approval,
      actorQuery.data,
      permissionsQuery.data ?? [],
    );
    return reason === undefined ? {} : { disabledReason: reason };
  }

  const specs = negotiationActions({
    state,
    role: role ?? "buyer",
    allowedActions: relevantApproval?.allowed_actions ?? [],
    firewallOk: firewall?.ok ?? null,
    firewallReasons,
    approvalStatus: relevantApproval?.status ?? null,
    simulationEnabled,
    sendPrepared: mailto !== null,
    drafting: negotiation.drafting,
  });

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
      case "open_approvals":
        window.location.assign("/approvals");
        done();
        break;
      case "copy_mailto":
        if (mailto === null) {
          sendMutation.mutate(undefined, { onSettled: done });
        } else {
          void navigator.clipboard.writeText(mailto).finally(done);
        }
        break;
      case "mark_sent":
        markSentMutation.mutate(undefined, { onSettled: done });
        break;
      case "reassess":
        reassessMutation.mutate(undefined, { onSettled: done });
        break;
      case "accept_counter":
        acceptCounterMutation.mutate(undefined, { onSettled: done });
        break;
      case "close_won":
        closeMutation.mutate("won", { onSettled: done });
        break;
      case "close_lost":
        closeMutation.mutate("lost", { onSettled: done });
        break;
      case "open_savings":
        window.location.assign("/savings");
        done();
        break;
      case "set_target":
        done();
        break;
    }
  }

  return (
    <section aria-labelledby="negotiation-heading" className="max-w-[1500px]">
      <a className="text-xs text-mut underline" href="/negotiations">
        Back to negotiations
      </a>
      <div className="mt-3 flex flex-wrap items-center gap-3 border-b border-line pb-4">
        <div>
          <h1 id="negotiation-heading" className="mt-1 text-lg font-semibold">
            {negotiation.supplier_name ?? "unknown supplier"}
            {" · "}
            {negotiation.item_name ?? "unknown item"}
          </h1>
        </div>
        <span
          className={`inline-block border px-1.5 py-0.5 text-[11px] uppercase ${riskClass(negotiation.risk_tier)}`}
        >
          {negotiation.risk_tier ?? "unscored"} risk
        </span>
        <p
          data-testid="state-current"
          className="font-mono text-[11px] uppercase text-mut"
        >
          {state}
        </p>
      </div>

      <div className="mt-4">
        <Stepper state={state} />
      </div>

      {actionError ? (
        <p role="alert" className="mt-3 text-xs text-bad">
          {actionError}
        </p>
      ) : null}
      {negotiation.drafting ? (
        <p role="status" data-testid="drafting" className="mt-3 text-xs text-mut">
          Drafting the ask. It appears here when the model answers.
        </p>
      ) : null}
      {negotiation.draft_error ? (
        <p role="alert" data-testid="draft-error" className="mt-3 text-xs text-bad">
          {negotiation.draft_error}
        </p>
      ) : null}

      <div className="mt-4">
        {state === "INITIATED" ? (
          <div>
            <p className="text-xs text-mut">
              Baseline {formatPrice(negotiation.baseline_price)},
              reference {formatPrice(negotiation.reference_price)}, policy
              floor {formatPrice(negotiation.policy_floor)}{" "}
              {negotiation.currency}.
            </p>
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
          <div>
            <dl className="grid grid-cols-2 gap-4 border border-line p-3 text-xs sm:grid-cols-4">
              <div>
                <dt className="text-mut">Target</dt>
                <dd className="mt-1">{formatPrice(negotiation.target_price)}</dd>
              </div>
              <div>
                <dt className="text-mut">Walk-away</dt>
                <dd className="mt-1">{formatPrice(negotiation.walk_away_price)}</dd>
              </div>
              <div>
                <dt className="text-mut">Policy floor</dt>
                <dd className="mt-1">{formatPrice(negotiation.policy_floor)}</dd>
              </div>
              <div>
                <dt className="text-mut">Round</dt>
                <dd className="mt-1">{negotiation.round}</dd>
              </div>
            </dl>
            <ActionsBar
              specs={specs}
              role={role ?? "buyer"}
              busy={busy}
              preselected={preselectedAction(recommendation)}
              onAction={runAction}
            />
            {recommendation !== null ? (
              <Recommendation result={recommendation} />
            ) : null}
          </div>
        ) : null}

        {(state === "ASK_DRAFTED" ||
          state === "WAITING_APPROVAL" ||
          state === "SENT") &&
        outMessage !== null ? (
          <div>
            <div className="grid gap-4 lg:grid-cols-2">
              <div>
                <h3 className="text-xs font-semibold uppercase tracking-wide">
                  Draft to {negotiation.supplier_name ?? "supplier"} round{" "}
                  {outMessage.round}
                </h3>
                <div className="mt-2">
                  <DraftEditor
                    body={outMessage.body}
                    claims={firewall?.claims ?? []}
                    editable={state === "ASK_DRAFTED"}
                    busy={editMutation.isPending}
                    onSave={(body) => {
                      setActionError(null);
                      editMutation.mutate(body);
                    }}
                  />
                </div>
                <p className="mt-2 text-[11px] text-dim">
                  green = verified against the ledger, grey strike = excluded by
                  do-not-cite, red = blocked, no evidence
                </p>
              </div>
              <div>
                <h3 className="text-xs font-semibold uppercase tracking-wide">
                  Evidence firewall
                </h3>
                <div className="mt-2">
                  <FirewallTable claims={firewall?.claims ?? []} timezone={timezone} />
                </div>
                <div className="mt-3">
                  <PolicyLine
                    riskTier={negotiation.risk_tier}
                    policySummary={negotiation.policy_summary}
                    approval={relevantApproval}
                  />
                </div>
              </div>
            </div>

            {state === "WAITING_APPROVAL" &&
            relevantApproval !== null &&
            relevantApproval.status === "pending" ? (
              <div className="mt-3">
                <DecisionButtons
                  approval={relevantApproval}
                  allowedActions={relevantApproval.allowed_actions}
                  {...decisionReason(relevantApproval)}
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
            ) : null}

            {state === "SENT" ? (
              <p className="mt-3 text-xs text-ok">
                Sent{outMessage.sent_at ? ` ${formatTenantDateTime(outMessage.sent_at, timezone)}` : ""}
                {outMessage.message_id
                  ? `, message ${outMessage.message_id}`
                  : ""}
                . Waiting for the supplier's reply.
              </p>
            ) : null}

            {mailto !== null && state === "WAITING_APPROVAL" ? (
              <p className="mt-2 text-[11px] text-mut">
                <a className="underline" href={mailto}>
                  Open mail client
                </a>
              </p>
            ) : null}

            <ActionsBar
              specs={specs.filter(
                (spec) => spec.id !== "approve" && spec.id !== "reject",
              )}
              role={role ?? "buyer"}
              busy={busy}
              onAction={runAction}
            />
          </div>
        ) : null}

        {state === "SUPPLIER_RESPONSE" ? (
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
        ) : null}

        {state === "ACCEPT" ? (
          <div>
            <p className="text-xs text-ok">
              {acceptedCopy(inMessage?.classification, negotiation.target_price)}
            </p>
            <ActionsBar
              specs={specs}
              role={role ?? "buyer"}
              busy={busy}
              onAction={runAction}
            />
          </div>
        ) : null}

        {state === "COUNTER" ? (
          <div>
            <p className="text-xs text-warn">Supplier countered.</p>
            <CounterFields classification={inMessage?.classification} />
            <p className="mt-2 text-xs text-mut">
              Your target {formatPrice(negotiation.target_price)}, walk-away{" "}
              {formatPrice(negotiation.walk_away_price)}.
            </p>
            <ActionsBar
              specs={specs}
              role={role ?? "buyer"}
              busy={busy}
              preselected={preselectedAction(recommendation)}
              onAction={runAction}
            />
            {recommendation !== null ? (
              <Recommendation result={recommendation} />
            ) : null}
          </div>
        ) : null}

        {state === "REJECT" ? (
          <div>
            <p className="text-xs text-bad">Supplier rejected the ask.</p>
            <ActionsBar
              specs={specs}
              role={role ?? "buyer"}
              busy={busy}
              onAction={runAction}
            />
          </div>
        ) : null}

        {state === "CLOSED" ? (
          <div>
            <p className="text-xs text-ok">
              Closed {negotiation.closed_outcome ?? ""}
              {negotiation.closed_at ? ` at ${formatTenantDateTime(negotiation.closed_at, timezone)}` : ""}.
            </p>
            <ActionsBar
              specs={specs}
              role={role ?? "buyer"}
              busy={busy}
              onAction={runAction}
            />
          </div>
        ) : null}
      </div>

      <div className="mt-6 border-t border-line pt-4">
        <h3 className="text-xs font-semibold uppercase tracking-wide">
          Audit log
        </h3>
        <div className="mt-2">
          <AuditList negotiationId={negotiation.id} />
        </div>
      </div>
    </section>
  );
}
