import { useQuery } from "@tanstack/react-query";
import { createFileRoute } from "@tanstack/react-router";
import { useEffect } from "react";
import type { ReactElement } from "react";

import { isApiError } from "@/api/client";
import type { components } from "@/api/types";
import { ApprovalsTable } from "@/components/approvals/ApprovalsTable";
import { RiskTierTable } from "@/components/approvals/RiskTierTable";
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
      {policyQuery.isPending ? (
        <p className="mt-8 text-xs text-mut">Loading risk tier policy</p>
      ) : null}
      {policyQuery.isError ? (
        <p role="alert" className="mt-8 text-xs text-bad">
          {errorTitle(policyQuery.error)}
        </p>
      ) : null}
      {policyQuery.data ? <RiskTierTable policy={policyQuery.data} /> : null}
    </div>
  );
}
