import { useQuery } from "@tanstack/react-query";
import { createFileRoute } from "@tanstack/react-router";
import { useEffect } from "react";
import type { ReactElement } from "react";

import { isApiError } from "@/api/client";
import type { components } from "@/api/types";
import { ApprovalsTable } from "@/components/approvals/ApprovalsTable";
import { RiskTierTable } from "@/components/approvals/RiskTierTable";
import { SkeletonRows } from "@/components/ui/states";
import { apiClient } from "@/lib/apiClient";

type Policy = components["schemas"]["NegotiationPolicyRead"];

export const Route = createFileRoute("/approvals")({
  component: ApprovalsPage,
});

function errorTitle(error: unknown): string {
  if (isApiError(error)) return error.title;
  if (error instanceof Error && error.message.trim() !== "") {
    return error.message;
  }
  return "The approval policy could not be loaded";
}

export function ApprovalsPage(): ReactElement {
  const policyQuery = useQuery({
    queryKey: ["policy"],
    queryFn: async (): Promise<Policy> => {
      const { data } = await apiClient.GET("/policy");
      if (data === undefined) throw new Error("The API returned no policy");
      return data;
    },
    staleTime: 0,
    refetchOnWindowFocus: true,
  });

  useEffect(() => {
    document.title = "Approvals · APRON";
  }, []);

  return (
    <div>
      <ApprovalsTable
        {...(policyQuery.data === undefined
          ? {}
          : { policy: policyQuery.data })}
      />
      {/* Reference, not work: collapsed below the decisions. */}
      <details className="mt-8 max-w-3xl text-xs">
        <summary className="cursor-pointer text-mut hover:text-fg">Risk tier policy: who approves what</summary>
        {policyQuery.data ? <RiskTierTable policy={policyQuery.data} /> : null}
        {policyQuery.isPending ? <SkeletonRows label="Loading the policy" rows={4} columns={3} /> : null}
        {policyQuery.isError ? <p className="mt-2 text-bad">{errorTitle(policyQuery.error)}</p> : null}
      </details>
    </div>
  );
}
