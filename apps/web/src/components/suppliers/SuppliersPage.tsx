import { useEffect } from "react";
import type { ReactElement } from "react";

import { ListDetail } from "@/components/ui/ListDetail";

import { SupplierList, type SuppliersSearch } from "./SupplierList";
import { SupplierRecord } from "./SupplierRecord";

/**
 * Suppliers: the list with the selected supplier beside it. `/suppliers` and `/suppliers/$id`
 * both render this; the path's id is the selection, and on a phone the record is its own screen.
 */
export function SuppliersPage({
  selectedId,
  search,
  onSearchChange,
  onBack,
}: {
  selectedId: string | undefined;
  search: SuppliersSearch;
  onSearchChange: (patch: Partial<SuppliersSearch>) => void;
  onBack: () => void;
}): ReactElement {
  useEffect(() => {
    document.title = "Suppliers · APRON";
  }, []);

  return (
    <section aria-labelledby="suppliers-heading" className="max-w-7xl">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 id="suppliers-heading" className="text-lg font-semibold">
            Suppliers
          </h1>
          <p className="mt-0.5 text-xs text-mut">
            Who you buy from, what you spend, and whether their prices may be quoted to others.
          </p>
        </div>
        <input
          aria-label="Search suppliers"
          placeholder="Search suppliers"
          className="w-full rounded-[7px] border border-line bg-bg px-2.5 py-1.5 text-xs text-fg placeholder:text-dim focus:border-fg focus:outline-none sm:w-60"
          type="search"
          value={search.suppliers_q ?? ""}
          onChange={(event) => {
            onSearchChange({ suppliers_q: event.target.value === "" ? undefined : event.target.value });
          }}
        />
      </div>
      <ListDetail
        list={<SupplierList search={search} onSearchChange={onSearchChange} selectedId={selectedId} />}
        detail={selectedId === undefined ? null : <SupplierRecord key={selectedId} supplierId={selectedId} />}
        placeholder="Pick a supplier to see its spend, prices and documents."
        backLabel="Suppliers"
        onBack={onBack}
        listWidth="420px"
      />
    </section>
  );
}
