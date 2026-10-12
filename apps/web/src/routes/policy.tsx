import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { createFileRoute } from "@tanstack/react-router";
import { useEffect, useMemo, useRef, useState } from "react";
import type { ReactElement } from "react";

import { isApiError } from "@/api/client";
import type { components } from "@/api/types";
import {
  PolicyHeading,
  PolicyScreen,
  PolicySkeleton,
} from "@/components/policy/PolicyScreen";
import type { PolicyDraft } from "@/components/policy/policyDraft";
import {
  changedFields,
  policyBody,
  toDraft,
} from "@/components/policy/policyDraft";
import { ErrorState } from "@/components/ui/states";
import { apiClient } from "@/lib/apiClient";
import { isAdmin, useRole } from "@/lib/auth";
import { failureReason, refreshFailed } from "@/lib/staleNote";
import { useTenantTimezone } from "@/lib/tenantTime";

type Policy = components["schemas"]["NegotiationPolicyRead"];

export const Route = createFileRoute("/policy")({
  component: PolicyPage,
});

const DRY_RUN_DEBOUNCE_MS = 300;

/**
 * The negotiation policy. Every edit, the autonomy level included, stays a draft named at
 * the top until Save: limits go to `PUT /policy`, the level to `PUT /settings`. The open
 * drafts are re-checked against the unsaved limits as they move.
 */
export function PolicyPage(): ReactElement {
  const role = useRole();
  const readOnly = !isAdmin(role);
  const timezone = useTenantTimezone();
  const queryClient = useQueryClient();
  const [draft, setDraft] = useState<PolicyDraft | null>(null);
  const [debounced, setDebounced] = useState<PolicyDraft | null>(null);
  const [saveError, setSaveError] = useState<string | null>(null);
  // A double click lands before the disabled Save re-renders; the ref closes that gap.
  const saving = useRef(false);

  const policyQuery = useQuery({
    queryKey: ["policy"],
    queryFn: async (): Promise<Policy> => {
      const { data } = await apiClient.GET("/policy");
      if (data === undefined) throw new Error("The API returned no policy");
      return data;
    },
  });

  // Until the first edit the form shows the stored policy; ``draft`` only exists once
  // something changed, so a refetch never clobbers unsaved edits.
  const stored = useMemo(
    () => (policyQuery.data === undefined ? null : toDraft(policyQuery.data)),
    [policyQuery.data],
  );
  const values = draft ?? stored;

  useEffect(() => {
    if (values === null) return;
    const timer = setTimeout(() => {
      setDebounced(values);
    }, DRY_RUN_DEBOUNCE_MS);
    return () => {
      clearTimeout(timer);
    };
  }, [values]);

  // Keyed by the limits alone: moving the level does not re-check the open drafts.
  const dryRunBody = debounced === null ? null : policyBody(debounced);
  const dryRun = useQuery({
    queryKey: ["policy-dry-run", dryRunBody],
    enabled: dryRunBody !== null,
    queryFn: async () => {
      if (dryRunBody === null) return [];
      const { data } = await apiClient.POST("/policy/dry-run", {
        body: dryRunBody,
      });
      if (data === undefined) throw new Error("The API returned no dry run");
      return data;
    },
  });

  const saveMutation = useMutation({
    mutationFn: async ({
      next,
      base,
    }: {
      next: PolicyDraft;
      base: PolicyDraft;
    }) => {
      const changed = changedFields(next, base);
      if (changed.some((field) => field !== "autonomy_level")) {
        const { data } = await apiClient.PUT("/policy", {
          body: policyBody(next),
        });
        if (data === undefined) throw new Error("The API returned no policy");
        // Stored at once: if the level then fails, the limits still read as saved.
        queryClient.setQueryData(["policy"], data);
      }
      if (changed.includes("autonomy_level")) {
        const { data } = await apiClient.PUT("/settings", {
          body: { autonomy_level: next.autonomy_level },
        });
        if (data === undefined) throw new Error("The API returned no settings");
        queryClient.setQueryData<Policy>(["policy"], (old) =>
          old === undefined
            ? old
            : { ...old, autonomy_level: data.autonomy_level },
        );
        void queryClient.invalidateQueries({ queryKey: ["settings"] });
      }
    },
    onSuccess: () => {
      setSaveError(null);
      setDraft(null);
    },
    onError: (error) => {
      setSaveError(
        `The policy could not be saved: ${isApiError(error) ? error.title : "the change was not applied"}.`,
      );
    },
  });

  useEffect(() => {
    document.title = "Policy · APRON";
  }, []);

  if (policyQuery.isPending) return <PolicySkeleton />;
  if (policyQuery.isError && policyQuery.data === undefined) {
    return (
      <div className="max-w-5xl">
        <PolicyHeading />
        <ErrorState
          message={`Couldn't load the policy: ${failureReason(policyQuery.error)}.`}
          onRetry={() => void policyQuery.refetch()}
        />
      </div>
    );
  }

  const policy = policyQuery.data;
  const base = stored ?? toDraft(policy);
  return (
    <PolicyScreen
      notice={
        policyQuery.isError ? (
          <ErrorState
            message={refreshFailed(
              "the policy",
              policyQuery.error,
              policyQuery.dataUpdatedAt,
              timezone,
            )}
            onRetry={() => void policyQuery.refetch()}
          />
        ) : null
      }
      policy={policy}
      draft={values ?? base}
      saved={base}
      readOnly={readOnly}
      impact={dryRun.data}
      impactPending={dryRun.isFetching}
      impactError={
        dryRun.isError
          ? `Couldn't check open drafts: ${failureReason(dryRun.error)}.`
          : null
      }
      saving={saveMutation.isPending}
      saveError={saveError}
      onDraftChange={(field, value) => {
        setDraft((previous) => ({ ...(previous ?? base), [field]: value }));
      }}
      onDiscard={() => {
        setDraft(null);
        setSaveError(null);
      }}
      onSave={() => {
        if (draft === null || saving.current) return;
        saving.current = true;
        saveMutation.mutate(
          { next: draft, base },
          {
            onSettled: () => {
              saving.current = false;
            },
          },
        );
      }}
    />
  );
}
