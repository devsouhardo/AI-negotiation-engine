import { useQuery, useQueryClient } from "@tanstack/react-query";
import { createFileRoute } from "@tanstack/react-router";
import { useEffect, useMemo, useState } from "react";
import type { ReactElement } from "react";

import { isApiError } from "@/api/client";
import type { components } from "@/api/types";
import { ConstraintList } from "@/components/contracts/ConstraintList";
import { ContractsTable } from "@/components/contracts/ContractsTable";
import { UploadFile } from "@/components/UploadFile";
import { apiClient } from "@/lib/apiClient";

type Contract = components["schemas"]["ContractOut"];
type Supplier = components["schemas"]["SupplierOut"];

export const Route = createFileRoute("/contracts/")({
  component: ContractsPage,
});

function errorTitle(error: unknown): string {
  if (isApiError(error)) return error.title;
  if (error instanceof Error && error.message.trim() !== "")
    return error.message;
  return "The contracts could not be loaded";
}

export function ContractsPage(): ReactElement {
  const queryClient = useQueryClient();
  const [uploadOpen, setUploadOpen] = useState(false);
  const [uploadSupplierId, setUploadSupplierId] = useState<string | null>(null);
  const contractsQuery = useQuery({
    queryKey: ["contracts"],
    queryFn: async (): Promise<Contract[]> => {
      const response = await apiClient.GET("/contracts", {
        params: { query: { limit: 200, offset: 0 } },
      });
      if (response.data === undefined) throw new Error("No contracts returned");
      return response.data.items;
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

  const supplierNames = useMemo(
    () => new Map((suppliersQuery.data ?? []).map(({ id, name }) => [id, name])),
    [suppliersQuery.data],
  );

  useEffect(() => {
    document.title = "Contracts · APRON";
  }, []);

  function handleDocumentCreated(): void {
    setUploadOpen(false);
    setUploadSupplierId(null);
    void queryClient.invalidateQueries({ queryKey: ["contracts"] });
    void queryClient.invalidateQueries({ queryKey: ["documents"] });
  }

  return (
    <section aria-labelledby="contracts-heading" className="max-w-[1600px]">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 id="contracts-heading" className="text-lg font-semibold">
            Contracts
          </h1>
          <p className="mt-1 text-xs text-mut">
            Structured constraints control policy checks. Clause text links to
            the source document.
          </p>
        </div>
        <button
          type="button"
          className="border border-fg px-3 py-1.5 text-xs font-semibold hover:bg-fg hover:text-bg"
          onClick={() => {
            setUploadOpen((open) => !open);
            setUploadSupplierId(null);
          }}
        >
          {uploadOpen ? "Close upload" : "Upload contract"}
        </button>
      </div>

      {uploadOpen ? (
        <div className="mt-4 max-w-xl">
          <UploadFile
            kind="contract"
            onCreated={handleDocumentCreated}
            supplier={{
              suppliers: suppliersQuery.data ?? [],
              supplierId: uploadSupplierId,
              onSupplierChange: setUploadSupplierId,
            }}
          />
        </div>
      ) : null}

      {contractsQuery.isPending ? (
        <p className="mt-6 text-xs text-mut">Loading contracts</p>
      ) : null}
      {contractsQuery.isError ? (
        <p role="alert" className="mt-6 text-xs text-bad">
          {errorTitle(contractsQuery.error)}
        </p>
      ) : null}
      {contractsQuery.isSuccess && contractsQuery.data.length === 0 ? (
        <p className="mt-6 text-xs text-mut">No contracts have been uploaded.</p>
      ) : null}

      {contractsQuery.isSuccess && contractsQuery.data.length > 0 ? (
        <>
          <div className="mt-6">
            <ContractsTable
              contracts={contractsQuery.data}
              supplierNames={supplierNames}
            />
          </div>
          <section aria-labelledby="constraints-in-use-heading" className="mt-6">
            <h2
              id="constraints-in-use-heading"
              className="text-sm font-semibold"
            >
              Constraints in use
            </h2>
            <div className="mt-3 space-y-4">
              {contractsQuery.data
                .filter((contract) =>
                  contract.constraints.some(
                    (constraint) => (constraint.used_by?.length ?? 0) > 0,
                  ),
                )
                .map((contract) => (
                  <section
                    className="border-b border-line/60 pb-3"
                    key={contract.id}
                  >
                    <h3 className="text-xs font-semibold">
                      {contract.reference ?? contract.id.slice(0, 8)}
                      <span className="ml-2 font-normal text-mut">
                        {supplierNames.get(contract.supplier_id) ??
                          contract.supplier_id.slice(0, 8)}
                      </span>
                    </h3>
                    <ConstraintList contract={contract} onlyUsed />
                  </section>
                ))}
            </div>
          </section>
        </>
      ) : null}
    </section>
  );
}
