import { createFileRoute } from "@tanstack/react-router";
import type { ReactElement } from "react";

import { validateSuppliersSearch } from "@/components/suppliers/SupplierList";
import { SuppliersPage } from "@/components/suppliers/SuppliersPage";

export const Route = createFileRoute("/suppliers/")({
  validateSearch: validateSuppliersSearch,
  component: SuppliersIndex,
});

function SuppliersIndex(): ReactElement {
  const search = Route.useSearch();
  const navigate = Route.useNavigate();
  return (
    <SuppliersPage
      selectedId={undefined}
      search={search}
      onSearchChange={(patch) => {
        void navigate({ search: (current) => ({ ...current, ...patch }), replace: true });
      }}
      onBack={() => undefined}
    />
  );
}
