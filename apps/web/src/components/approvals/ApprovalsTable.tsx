import { useMemo, useState } from "react";
import type { ReactElement } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { isApiError } from "@/api/client";
import type { components } from "@/api/types";
import { apiClient } from "@/lib/apiClient";
import { authClient } from "@/lib/auth";
import { formatTenantDate, useTenantTimezone } from "@/lib/tenantTime";

import { DecisionButtons, type ApprovalAction } from "./DecisionButtons";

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

const STATUS_LABELS: Record<ApprovalStatus, string> = {
  pending: "Pending",
  approved: "Approved",
  rejected: "Rejected",
  auto: "Auto-approved",
  cancelled: "Cancelled",
};

const STATUS_CLASSES: Record<ApprovalStatus, string> = {
  pending: "border-warn text-warn",
  approved: "border-ok text-ok",
  rejected: "border-bad text-bad",
  auto: "border-ok text-ok",
  cancelled: "border-line text-mut",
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
    return { actions: [], reason: "Checking permissions" };
  }

  const isRequester = approval.requested_by === actor.user_id;
  if (
    isRequester &&
    (approval.risk_tier === "high" || approval.risk_tier === "critical")
  ) {
    return { actions: [], reason: "you requested this" };
  }
  if (
    isRequester &&
    approval.risk_tier === "medium" &&
    actor.role !== "admin"
  ) {
    return { actions: [], reason: "you requested this" };
  }

  if (!permissions.includes(TIER_PERMISSIONS[approval.risk_tier])) {
    return {
      actions: [],
      reason:
        approval.risk_tier === "high" || approval.risk_tier === "critical"
          ? "admin only"
          : "not permitted",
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

function riskClass(tier: RiskTier): string {
  switch (tier) {
    case "low":
      return "border-ok text-ok";
    case "medium":
      return "border-warn text-warn";
    case "high":
    case "critical":
      return "border-bad text-bad";
  }
}

function needsLabel(
  approval: Approval,
  policy: Policy | null | undefined,
): string {
  switch (approval.risk_tier) {
    case "low":
      return policy?.auto_send_low_risk === false
        ? "Buyer approval"
        : "Policy (low risk)";
    case "medium":
      return policy?.medium_requires_approval === false
        ? "Auto-send permitted"
        : "Buyer or admin";
    case "high":
      return "Admin";
    case "critical":
      return "Admin, mandatory";
  }
}

function requesterLabel(
  approval: Approval,
  organization: ReturnType<typeof authClient.useActiveOrganization>,
): string {
  const members = organization.data === null ? [] : organization.data.members;
  const member = members.find(
    (candidate) => candidate.user.id === approval.requested_by,
  );
  return member?.user.name || member?.user.email || approval.requested_by;
}

function subjectHref(approval: Approval): string {
  if (approval.subject_type === "negotiation_message") {
    return `/negotiations/${approval.subject_id}`;
  }
  return `/${approval.subject_type}/${approval.subject_id}`;
}

type DecisionVariables = {
  approval: Approval;
  action: ApprovalAction;
  note?: string;
};

export function ApprovalsTable({ policy }: ApprovalsTableProps): ReactElement {
  const organization = authClient.useActiveOrganization();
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
            Risk tier decides who must approve. Critical actions cannot be
            waived by policy.
          </p>
        </div>
        <div className="flex flex-wrap gap-3 text-xs">
          <label className="grid gap-1 text-[11px] text-mut">
            Status
            <select
              aria-label="Status filter"
              className="border border-line bg-bg px-2 py-1 text-xs text-fg"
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
              className="border border-line bg-bg px-2 py-1 text-xs text-fg"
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

      {approvalsQuery.isPending ? (
        <p className="mt-6 text-xs text-mut">Loading approvals</p>
      ) : null}
      {approvalsQuery.isError ? (
        <p role="alert" className="mt-6 text-xs text-bad">
          {errorTitle(approvalsQuery.error)}
        </p>
      ) : null}
      {actionError ? (
        <p role="alert" className="mt-4 text-xs text-bad">
          {actionError.message}
        </p>
      ) : null}
      {!approvalsQuery.isPending &&
      !approvalsQuery.isError &&
      visibleApprovals.length === 0 ? (
        <p className="mt-6 text-xs text-mut">
          No approvals match these filters.
        </p>
      ) : null}

      {visibleApprovals.length > 0 ? (
        <div
          className="relative mt-6 overflow-x-auto"
          tabIndex={0}
          aria-label="Approvals"
        >
          {/* Focusable so a keyboard can scroll the table sideways (axe scrollable-region-focusable).
              Relative so the rows' sr-only labels (absolute) stay inside the scroll box instead of
              widening the page at 390 px. */}
          <table
            data-testid="approvals-table"
            className="w-full min-w-[980px] border-collapse text-xs"
          >
            <thead>
              <tr className="border-b border-line text-left text-mut">
                <th className="py-2 pr-4 font-normal">ID</th>
                <th className="py-2 pr-4 font-normal">Action</th>
                <th className="py-2 pr-4 font-normal">Risk</th>
                <th className="py-2 pr-4 font-normal">Why this tier</th>
                <th className="py-2 pr-4 font-normal">Needs</th>
                <th className="py-2 pr-4 font-normal">Requested</th>
                <th className="py-2 pr-4 font-normal">Status</th>
                <th className="py-2 text-right font-normal">Decision</th>
              </tr>
            </thead>
            <tbody>
              {visibleApprovals.map((approval) => {
                const access = decisionAccess(
                  approval,
                  actorQuery.data,
                  permissionsQuery.data ?? [],
                );
                const busy =
                  decisionMutation.isPending &&
                  decisionMutation.variables.approval.id === approval.id;
                const decidedBy = approval.decided_by
                  ? `by ${approval.decided_by}`
                  : null;
                return (
                  <tr
                    key={approval.id}
                    data-testid={`approval-row-${approval.id}`}
                    className="border-b border-line/60 align-top"
                  >
                    <td className="whitespace-nowrap py-3 pr-4 font-mono text-[11px] text-mut">
                      {approval.id}
                    </td>
                    <td className="max-w-sm py-3 pr-4">
                      <a className="underline" href={subjectHref(approval)}>
                        {approval.subject_summary ?? approval.subject_type}
                      </a>
                    </td>
                    <td className="whitespace-nowrap py-3 pr-4">
                      <span
                        className={`inline-block border px-1.5 py-0.5 text-[11px] uppercase ${riskClass(approval.risk_tier)}`}
                      >
                        {approval.risk_tier}
                      </span>
                    </td>
                    <td className="max-w-xs py-3 pr-4 text-mut">
                      {approval.why_this_tier.join("; ") || approval.reason}
                    </td>
                    <td className="whitespace-nowrap py-3 pr-4 text-mut">
                      {needsLabel(approval, policy)}
                    </td>
                    <td className="whitespace-nowrap py-3 pr-4 text-mut">
                      <span className="block">
                        {requesterLabel(approval, organization)}
                      </span>
                      <span className="block text-dim">
                        {formatTenantDate(approval.created_at, timezone)}
                      </span>
                    </td>
                    <td className="whitespace-nowrap py-3 pr-4">
                      <span
                        className={`inline-block border px-1.5 py-0.5 text-[11px] ${STATUS_CLASSES[approval.status]}`}
                      >
                        {STATUS_LABELS[approval.status]}
                      </span>
                      {decidedBy ? (
                        <span className="mt-1 block text-dim">{decidedBy}</span>
                      ) : null}
                    </td>
                    <td className="py-3 text-right">
                      {approval.status === "pending" ? (
                        <DecisionButtons
                          approval={approval}
                          allowedActions={access.actions}
                          {...(access.reason === undefined
                            ? {}
                            : { disabledReason: access.reason })}
                          busy={busy}
                          onDecision={(action, note) => {
                            decide(approval, action, note);
                          }}
                        />
                      ) : (
                        <span className="text-dim">No action</span>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      ) : null}
    </section>
  );
}
