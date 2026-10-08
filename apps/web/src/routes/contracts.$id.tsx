import { useQuery } from "@tanstack/react-query";
import { createFileRoute } from "@tanstack/react-router";
import { useEffect } from "react";
import type { ReactElement } from "react";

import { isApiError, isNotFoundError } from "@/api/client";
import type { components } from "@/api/types";
import { ConstraintList } from "@/components/contracts/ConstraintList";
import { NotFoundState } from "@/components/NotFoundState";
import { apiClient } from "@/lib/apiClient";

type Contract = components["schemas"]["ContractOut"];
type Supplier = components["schemas"]["SupplierOut"];

const DATE_FORMAT: Intl.DateTimeFormatOptions = {
  year: "numeric",
  month: "short",
  day: "2-digit",
  timeZone: "UTC",
};

function dateLabel(value: string | null): string {
  if (value === null) return "Not set";
  const date = new Date(`${value}T00:00:00Z`);
  return Number.isNaN(date.valueOf())
    ? value
    : new Intl.DateTimeFormat("en-US", DATE_FORMAT).format(date);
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

  if (contractQuery.isError && isNotFoundError(contractQuery.error)) {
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
        <p className="mt-5 text-xs text-mut">Loading contract</p>
      ) : null}
      {contractQuery.isError ? (
        <p role="alert" className="mt-5 text-xs text-bad">
          {errorTitle(contractQuery.error)}
        </p>
      ) : null}

      {contract ? (
        <>
          <header className="mt-5 border-b border-line pb-4">
            <h1 id="contract-detail-heading" className="text-lg font-semibold">
              {contract.reference ?? contract.id.slice(0, 8)}
            </h1>
            <p className="mt-1 text-sm">{supplierName ?? contract.supplier_id}</p>
            <p className="mt-1 text-xs text-mut">
              Effective {dateLabel(contract.effective_at)} / Expires{" "}
              {dateLabel(contract.expires_at)}
            </p>
            {contract.expiry_status === "active" &&
            contract.days_to_expiry !== null &&
            contract.days_to_expiry >= 0 &&
            contract.days_to_expiry <= 45 ? (
              <p className="mt-2 text-xs font-medium text-warn">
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
              <p className="mt-2 text-xs font-medium text-warn">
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
              Read-only clause facts and the opportunities or rules that depend
              on them. Corrections go through the review queue.
            </p>
            <ConstraintList contract={contract} />
          </section>
        </>
      ) : null}
    </section>
  );
}
