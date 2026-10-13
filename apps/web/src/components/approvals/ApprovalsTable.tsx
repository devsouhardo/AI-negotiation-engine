import { useMemo, useState } from "react";
import type { ReactElement } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";

import { isApiError } from "@/api/client";
import type { components } from "@/api/types";
import { EmptyState, ErrorState, SkeletonRows } from "@/components/ui/states";
import { StatusDot, type Tone } from "@/components/ui/status";
import { subjectLinkOptions } from "@/lib/subjectLink";
import { apiClient } from "@/lib/apiClient";
import { formatTenantDateTime, useTenantTimezone } from "@/lib/tenantTime";

import { ApprovalCard } from "./ApprovalCard";
import type { ApprovalAction } from "./DecisionButtons";

type Approval = components["schemas"]["ApprovalOut"];
type ApprovalStatus = components["schemas"]["ApprovalStatus"];
type Permission = components["schemas"]["Permission"];
type Policy = components["schemas"]["NegotiationPolicyRead"];
type Principal = components["schemas"]["Principal"];
type RiskTier = components["schemas"]["RiskTier"];

type StatusFilter = ApprovalStatus | "all";

export type ApprovalsTableProps = {
  policy?: Policy | null;
};

type DecisionAccess = {
  actions: ApprovalAction[];
  reason?: string;
};

const TIER_PERMISSIONS: Record<RiskTier, Permission> = {
  low: "approval.decide.medium",
  medium: "approval.decide.medium",
  high: "approval.decide.high",
  critical: "approval.decide.critical",
};

const STATUS: Record<ApprovalStatus, { label: string; tone: Tone }> = {
  pending: { label: "Pending", tone: "need" },
  approved: { label: "Approved", tone: "ok" },
  rejected: { label: "Rejected", tone: "bad" },
  auto: { label: "Auto-approved", tone: "ok" },
  cancelled: { label: "Cancelled", tone: "idle" },
};

/**
 * The server's `allowed_actions` on the row is the only source of truth for
 * what this viewer may do (CLAUDE.md: no client-side approval decisions). The
 * heuristic below never grants an action the server did not; it only picks a
 * human-readable reason to show on a disabled button when the server says no.
 */
export function decisionAccess(
  approval: Approval,
  actor: Principal | undefined,
  permissions: ReadonlyArray<Permission>,
): DecisionAccess {
  if (approval.allowed_actions.length > 0) {
    return { actions: approval.allowed_actions };
  }
  if (approval.status !== "pending") {
    return { actions: [], reason: "This approval is already decided" };
  }
  if (actor === undefined) {
    return { actions: [], reason: "Checking who can decide this" };
  }

  const isRequester = approval.requested_by === actor.user_id;
  if (
    isRequester &&
    (approval.risk_tier === "high" ||
      approval.risk_tier === "critical" ||
      (approval.risk_tier === "medium" && actor.role !== "admin"))
  ) {
    return { actions: [], reason: "You asked for this, so someone else decides it" };
  }

  if (!permissions.includes(TIER_PERMISSIONS[approval.risk_tier])) {
    return {
      actions: [],
      reason:
        approval.risk_tier === "high" || approval.risk_tier === "critical"
          ? "Only an admin can decide a high risk ask"
          : "Your role cannot decide this",
    };
  }

  return { actions: [] };
}

function errorTitle(error: unknown): string {
  if (isApiError(error)) return error.title;
  if (error instanceof Error && error.message.trim() !== "") {
    return error.message;
  }
  return "The approval action could not be completed";
}

type DecisionVariables = {
  approval: Approval;
  action: ApprovalAction;
  note?: string;
};

/** A decided approval: one dense line, kept for the record. */
function DecidedRow({ approval, timezone }: { approval: Approval; timezone: string | undefined }): ReactElement {
  const status = STATUS[approval.status];
  return (
    <li
      data-testid={`approval-row-${approval.id}`}
      className="grid gap-x-4 gap-y-0.5 border-b border-line/60 py-2.5 text-xs sm:grid-cols-[1fr_auto]"
    >
      <div className="min-w-0">
        <Link className="hover:underline" {...subjectLinkOptions(approval, { to: "/approvals" })}>
          {approval.subject_summary ?? "An ask to a supplier"}
        </Link>
        <p className="text-[11px] text-dim">
          {approval.risk_tier} risk · requested by {approval.requested_by_name} ·{" "}
          <span>{formatTenantDateTime(approval.created_at, timezone)}</span>
        </p>
      </div>
      <p className="sm:text-right">
        <StatusDot tone={status.tone}>{status.label}</StatusDot>
        {approval.decided_by_name ? <span className="text-dim"> by {approval.decided_by_name}</span> : null}
        {approval.status === "rejected" && approval.reason ? (
          <span className="block text-[11px] text-mut">{approval.reason}</span>
        ) : null}
      </p>
    </li>
  );
}

export function ApprovalsTable({ policy }: ApprovalsTableProps): ReactElement {
  const timezone = useTenantTimezone();
  const [statusFilter, setStatusFilter] = useState<StatusFilter>("all");
  const [tierFilter, setTierFilter] = useState<RiskTier | "">("");
  const [actionError, setActionError] = useState<{
    id: string;
    message: string;
  } | null>(null);
  const queryClient = useQueryClient();

  const approvalsQuery = useQuery({
    queryKey: ["approvals", statusFilter],
    queryFn: async (): Promise<Approval[]> => {
      const query: { status?: ApprovalStatus } = {};
      if (statusFilter !== "all") query.status = statusFilter;
      const { data } = await apiClient.GET("/approvals", {
        params: { query },
      });
      return data ?? [];
    },
    staleTime: 0,
    refetchOnWindowFocus: true,
  });

  const actorQuery = useQuery({
    queryKey: ["approval-principal"],
    queryFn: async (): Promise<Principal> => {
      const { data } = await apiClient.GET("/me");
      if (data === undefined) throw new Error("The API returned no principal");
      return data;
    },
    staleTime: 0,
    refetchOnWindowFocus: true,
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
    refetchOnWindowFocus: true,
  });

  const decisionMutation = useMutation<Approval, unknown, DecisionVariables>({
    mutationFn: async ({ approval, action, note }): Promise<Approval> => {
      if (action === "approve") {
        const { data } = await apiClient.POST(
          "/approvals/{approval_id}/approve",
          { params: { path: { approval_id: approval.id } } },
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
    onSuccess: () => {
      setActionError(null);
      void queryClient.invalidateQueries({ queryKey: ["approvals"] });
      void queryClient.invalidateQueries({ queryKey: ["negotiation"] });
      void queryClient.invalidateQueries({ queryKey: ["negotiations"] });
    },
    onError: (error, variables) => {
      setActionError({ id: variables.approval.id, message: errorTitle(error) });
    },
  });

  const visibleApprovals = useMemo(() => {
    const approvals = (approvalsQuery.data ?? []).filter(
      (approval) => tierFilter === "" || approval.risk_tier === tierFilter,
    );
    return [...approvals].sort((left, right) => {
      if (left.status === "pending" && right.status !== "pending") return -1;
      if (left.status !== "pending" && right.status === "pending") return 1;
      return right.created_at.localeCompare(left.created_at);
    });
  }, [approvalsQuery.data, tierFilter]);
  const pending = visibleApprovals.filter((approval) => approval.status === "pending");
  const decided = visibleApprovals.filter((approval) => approval.status !== "pending");

  function decide(
    approval: Approval,
    action: ApprovalAction,
    note?: string,
  ): void {
    setActionError(null);
    const variables: DecisionVariables = { approval, action };
    if (note !== undefined) variables.note = note;
    decisionMutation.mutate(variables);
  }

  return (
    <section aria-labelledby="approvals-heading" className="max-w-[1500px]">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 id="approvals-heading" className="text-lg font-semibold">
            Approvals
          </h1>
          <p className="mt-1 text-xs text-mut">
            {pending.length === 0
              ? "Nothing waits on a decision."
              : `${String(pending.length)} to decide. Each shows the email, where its numbers come from and the policy checks.`}
          </p>
        </div>
        <div className="flex flex-wrap gap-3 text-xs">
          <label className="grid gap-1 text-[11px] text-mut">
            Status
            <select
              aria-label="Status filter"
              className="rounded-md border border-line bg-bg px-2 py-1 text-xs text-fg"
              value={statusFilter}
              onChange={(event) => {
                setStatusFilter(event.target.value as StatusFilter);
              }}
            >
              <option value="all">All statuses</option>
              <option value="pending">Pending</option>
              <option value="approved">Approved</option>
              <option value="rejected">Rejected</option>
              <option value="auto">Auto-approved</option>
              <option value="cancelled">Cancelled</option>
            </select>
          </label>
          <label className="grid gap-1 text-[11px] text-mut">
            Tier
            <select
              aria-label="Tier filter"
              className="rounded-md border border-line bg-bg px-2 py-1 text-xs text-fg"
              value={tierFilter}
              onChange={(event) => {
                setTierFilter(event.target.value as RiskTier | "");
              }}
            >
              <option value="">All tiers</option>
              <option value="low">Low</option>
              <option value="medium">Medium</option>
              <option value="high">High</option>
              <option value="critical">Critical</option>
            </select>
          </label>
        </div>
      </div>

      {approvalsQuery.isPending ? <SkeletonRows label="Loading approvals" rows={3} columns={4} /> : null}
      {approvalsQuery.isError ? (
        <ErrorState
          message={errorTitle(approvalsQuery.error)}
          stale={approvalsQuery.data !== undefined}
          onRetry={() => {
            void approvalsQuery.refetch();
          }}
        />
      ) : null}
      {actionError ? (
        <p role="alert" className="mt-4 text-xs text-bad">
          {actionError.message}
        </p>
      ) : null}
      {approvalsQuery.isSuccess && visibleApprovals.length === 0 ? (
        <EmptyState
          title="No approvals match these filters."
          reason={
            statusFilter === "all" && tierFilter === ""
              ? "An approval appears here when a buyer submits a drafted ask that policy does not send on its own."
              : "Try All statuses and All tiers to see every approval."
          }
        />
      ) : null}

      {pending.length > 0 ? (
        <div className="mt-5 grid gap-4">
          {pending.map((approval) => {
            const access = decisionAccess(approval, actorQuery.data, permissionsQuery.data ?? []);
            return (
              <ApprovalCard
                key={approval.id}
                approval={approval}
                maxConcessionPct={policy?.max_concession_pct ?? null}
                actions={access.actions}
                {...(access.reason === undefined ? {} : { disabledReason: access.reason })}
                busy={decisionMutation.isPending && decisionMutation.variables.approval.id === approval.id}
                onDecision={(action, note) => {
                  decide(approval, action, note);
                }}
              />
            );
          })}
        </div>
      ) : null}

      {decided.length > 0 ? (
        <section aria-labelledby="decided-heading" className="mt-8">
          <h2 id="decided-heading" className="text-xs font-semibold">
            Decided
          </h2>
          <ul className="mt-1">
            {decided.map((approval) => (
              <DecidedRow key={approval.id} approval={approval} timezone={timezone} />
            ))}
          </ul>
        </section>
      ) : null}
    </section>
  );
}
