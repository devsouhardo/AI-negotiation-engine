import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import type { ReactElement } from "react";

import { documentSuppliersQuery } from "@/components/documents/DocumentsTable";
import { buttonClass } from "@/components/ui/button";
import { ListDetail } from "@/components/ui/ListDetail";
import { UploadFile } from "@/components/UploadFile";

import { ContractList, type ContractsSearch } from "./ContractList";
import { ContractRecord } from "./ContractRecord";

/**
 * Contracts: the list with the selected contract beside it, and the contract upload.
 * `/contracts` and `/contracts/$id` both render this; on a phone the contract is its own screen.
 */
export function ContractsPage({
  selectedId,
  search,
  onSearchChange,
  onBack,
}: {
  selectedId: string | undefined;
  search: ContractsSearch;
  onSearchChange: (patch: Partial<ContractsSearch>) => void;
  onBack: () => void;
}): ReactElement {
  const queryClient = useQueryClient();
  const suppliers = useQuery(documentSuppliersQuery);
  const [uploadOpen, setUploadOpen] = useState(false);
  const [uploadSupplierId, setUploadSupplierId] = useState<string | null>(null);

  useEffect(() => {
    document.title = "Contracts · APRON";
  }, []);

  function openUpload(): void {
    setUploadOpen(true);
  }

  return (
    <section aria-labelledby="contracts-heading" className="max-w-7xl">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 id="contracts-heading" className="text-lg font-semibold">
            Contracts
          </h1>
          <p className="mt-0.5 text-xs text-mut">The terms APRON reads from each contract and checks every ask against.</p>
        </div>
        <button
          type="button"
          className={buttonClass(uploadOpen ? "secondary" : "primary")}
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
            onCreated={() => {
              setUploadOpen(false);
              setUploadSupplierId(null);
              void queryClient.invalidateQueries({ queryKey: ["contracts"] });
              void queryClient.invalidateQueries({ queryKey: ["documents"] });
            }}
            supplier={{
              suppliers: suppliers.data ?? [],
              supplierId: uploadSupplierId,
              onSupplierChange: setUploadSupplierId,
            }}
          />
        </div>
      ) : null}

      <ListDetail
        list={
          <ContractList
            search={search}
            onSearchChange={onSearchChange}
            selectedId={selectedId}
            onUpload={openUpload}
          />
        }
        detail={
          selectedId === undefined ? null : (
            <ContractRecord key={selectedId} contractId={selectedId} onUpload={openUpload} />
          )
        }
        placeholder="Pick a contract to see its terms, quoted as written."
        backLabel="Contracts"
        onBack={onBack}
      />
    </section>
  );
}
