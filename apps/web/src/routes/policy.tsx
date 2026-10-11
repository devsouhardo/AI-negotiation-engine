import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { createFileRoute } from "@tanstack/react-router";
import { useEffect, useMemo, useRef, useState } from "react";
import type { ReactElement } from "react";

import { isApiError } from "@/api/client";
import type { components } from "@/api/types";
import { PolicyHeading, PolicyScreen, PolicySkeleton } from "@/components/policy/PolicyScreen";
import { ErrorState } from "@/components/ui/states";
import type { PolicyDraft } from "@/components/policy/policyDraft";
import { policyBody, sameDraft, toDraft } from "@/components/policy/policyDraft";
import { apiClient } from "@/lib/apiClient";
import { isAdmin, useRole } from "@/lib/auth";

type Policy = components["schemas"]["NegotiationPolicyRead"];

export const Route = createFileRoute("/policy")({
  component: PolicyPage,
});

function errorTitle(error: unknown, fallback: string): string {
  if (isApiError(error)) return error.title;
  if (error instanceof Error && error.message.trim() !== "") return error.message;
  return fallback;
}

const DRY_RUN_DEBOUNCE_MS = 300;

export function PolicyPage(): ReactElement {
  const role = useRole();
  const readOnly = !isAdmin(role);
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

  const dryRun = useQuery({
    queryKey: ["policy-dry-run", debounced],
    enabled: debounced !== null,
    queryFn: async () => {
      if (debounced === null) return [];
      const { data } = await apiClient.POST("/policy/dry-run", { body: policyBody(debounced) });
      if (data === undefined) throw new Error("The API returned no dry run");
      return data;
    },
  });

  const saveMutation = useMutation({
    mutationFn: async (values: PolicyDraft) => {
      const { data } = await apiClient.PUT("/policy", { body: policyBody(values) });
      if (data === undefined) throw new Error("The API returned no policy");
      return data;
    },
    onSuccess: (saved) => {
      setSaveError(null);
      setDraft(null);
      queryClient.setQueryData(["policy"], saved);
    },
    onError: (error) => {
      setSaveError(errorTitle(error, "The policy could not be saved"));
    },
  });

  const levelMutation = useMutation({
    mutationFn: async (level: number) => {
      const { data } = await apiClient.PUT("/settings", { body: { autonomy_level: level } });
      if (data === undefined) throw new Error("The API returned no settings");
      return data;
    },
    onSuccess: () => {
      setSaveError(null);
      void queryClient.invalidateQueries({ queryKey: ["policy"] });
      void queryClient.invalidateQueries({ queryKey: ["settings"] });
    },
    onError: (error) => {
      setSaveError(errorTitle(error, "The autonomy level could not be changed"));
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
          message={`Couldn't load the policy: ${errorTitle(policyQuery.error, "no answer from the API")}.`}
          onRetry={() => void policyQuery.refetch()}
        />
      </div>
    );
  }

  const policy = policyQuery.data;
  const base = stored ?? toDraft(policy);
  return (
    <>
      {policyQuery.isError ? (
        <ErrorState
          message={`Couldn't refresh the policy: ${errorTitle(policyQuery.error, "no answer from the API")}.`}
          stale
          onRetry={() => void policyQuery.refetch()}
        />
      ) : null}
      <PolicyScreen
        policy={policy}
        draft={values ?? base}
        readOnly={readOnly}
        impact={dryRun.data}
        impactPending={dryRun.isFetching}
        dirty={draft !== null && !sameDraft(draft, base)}
        saving={saveMutation.isPending}
        saveError={saveError}
        onDraftChange={(field, value) => {
          setDraft((previous) => ({ ...(previous ?? base), [field]: value }));
        }}
        onSave={() => {
          if (draft === null || saving.current) return;
          saving.current = true;
          saveMutation.mutate(draft, {
            onSettled: () => {
              saving.current = false;
            },
          });
        }}
        onSelectLevel={(level) => {
          levelMutation.mutate(level);
        }}
      />
    </>
  );
}
