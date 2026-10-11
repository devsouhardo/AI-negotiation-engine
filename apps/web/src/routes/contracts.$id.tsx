import { useQuery } from "@tanstack/react-query";
import { createFileRoute } from "@tanstack/react-router";
import { useEffect } from "react";
import type { ReactElement } from "react";

import { isApiError, isNotFoundError } from "@/api/client";
import type { components } from "@/api/types";
import { ConstraintList } from "@/components/contracts/ConstraintList";
import { NotFoundState } from "@/components/NotFoundState";
import { ErrorState, Skeleton } from "@/components/ui/states";
import { apiClient } from "@/lib/apiClient";
import { formatTenantDay } from "@/lib/tenantTime";

type Contract = components["schemas"]["ContractOut"];
type Supplier = components["schemas"]["SupplierOut"];

function dateLabel(value: string | null): string {
  // Contract dates are calendar days: never shifted by a timezone.
  return value === null ? "Not set" : formatTenantDay(value, undefined);
}

function errorTitle(error: unknown): string {
  if (isApiError(error)) return error.title;
  if (error instanceof Error && error.message.trim() !== "")
    return error.message;
  return "The contract could not be loaded";
}

export const Route = createFileRoute("/contracts/$id")({
  component: ContractDetailPage,
});

export function ContractDetailPage(): ReactElement {
  const { id } = Route.useParams();
  const contractQuery = useQuery({
    queryKey: ["contract", id],
    queryFn: async (): Promise<Contract> => {
      const response = await apiClient.GET("/contracts/{contract_id}", {
        params: { path: { contract_id: id } },
      });
      if (response.data === undefined)
        throw new Error("The API returned no contract");
      return response.data;
    },
  });
  const suppliersQuery = useQuery({
    queryKey: ["suppliers", "contracts"],
    queryFn: async (): Promise<Supplier[]> => {
      const response = await apiClient.GET("/suppliers", {
        params: { query: { limit: 200 } },
      });
      return response.data?.items ?? [];
    },
  });

  useEffect(() => {
    document.title = "Contract detail · APRON";
  }, []);

  if (
    contractQuery.isError &&
    contractQuery.data === undefined &&
    isNotFoundError(contractQuery.error)
  ) {
    return (
      <NotFoundState
        noun="contract"
        backHref="/contracts"
        backLabel="Back to contracts"
      />
    );
  }

  const contract = contractQuery.data;
  const supplierName = suppliersQuery.data?.find(
    (supplier) => supplier.id === contract?.supplier_id,
  )?.name;

  return (
    <section aria-labelledby="contract-detail-heading" className="max-w-5xl">
      <a className="text-xs text-mut underline hover:text-fg" href="/contracts">
        Back to contracts
      </a>

      {contractQuery.isPending ? (
        <div role="status" aria-label="Loading contract" className="mt-5">
          <div className="border-b border-line pb-4">
            <Skeleton className="h-5 w-56 max-w-full" />
            <Skeleton className="mt-2 h-3 w-40" />
            <Skeleton className="mt-2 h-2.5 w-64 max-w-full" />
          </div>
          <Skeleton className="mt-5 h-3 w-32" />
          {[0, 1, 2].map((row) => (
            <div key={row} className="mt-4 grid gap-2 border-l border-line pl-3">
              <Skeleton className="h-2.5 w-full" />
              <Skeleton className="h-2.5 w-3/4" />
            </div>
          ))}
        </div>
      ) : null}
      {contractQuery.isError ? (
        <ErrorState
          message={`Couldn't load this contract: ${errorTitle(contractQuery.error)}.`}
          stale={contract !== undefined}
          onRetry={() => void contractQuery.refetch()}
        />
      ) : null}

      {contract ? (
        <>
          <header className="mt-5 border-b border-line pb-4">
            <h1 id="contract-detail-heading" className="text-lg font-semibold">
              {contract.label}
            </h1>
            <p className="mt-1 text-sm">{supplierName ?? contract.supplier_name ?? "Unknown supplier"}</p>
            <p className="mt-1 text-xs text-mut">
              Effective {dateLabel(contract.effective_at)} / Expires{" "}
              {dateLabel(contract.expires_at)}
            </p>
            {contract.expiry_status === "active" &&
            contract.days_to_expiry !== null &&
            contract.days_to_expiry >= 0 &&
            contract.days_to_expiry <= 45 ? (
              <p className="mt-2 text-xs font-medium text-fg">
                Expires in {contract.days_to_expiry}d
              </p>
            ) : null}
            {contract.expiry_status === "expired" ? (
              <p className="mt-2 text-xs font-medium text-bad">
                Expired
                {contract.days_to_expiry === null
                  ? ""
                  : ` ${String(-contract.days_to_expiry)}d ago`}
              </p>
            ) : null}
            {contract.expiry_status === "auto_renewed" ? (
              <p className="mt-2 text-xs text-mut">
                Auto-renewed to {dateLabel(contract.renewed_until)}
              </p>
            ) : null}
            {contract.renewal_notice_missed ? (
              <p className="mt-2 text-xs font-medium text-bad">
                Renewal notice window missed
              </p>
            ) : null}
          </header>

          <section aria-labelledby="constraints-heading" className="mt-5">
            <h2 id="constraints-heading" className="text-sm font-semibold">
              Constraints in use
            </h2>
            <p className="mt-1 text-xs text-mut">
              Each term as written in the contract, and what depends on it. To
              correct one, answer its question in Check.
            </p>
            <ConstraintList contract={contract} />
          </section>
        </>
      ) : null}
    </section>
  );
}
