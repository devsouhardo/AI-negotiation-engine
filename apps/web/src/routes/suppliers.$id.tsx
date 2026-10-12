import { createFileRoute } from "@tanstack/react-router";
import type { ReactElement } from "react";

import { validateSuppliersSearch } from "@/components/suppliers/SupplierList";
import { SuppliersPage } from "@/components/suppliers/SuppliersPage";

// A link to a supplier opens the same list with that supplier selected beside it.
export const Route = createFileRoute("/suppliers/$id")({
  validateSearch: validateSuppliersSearch,
  component: SupplierSelected,
});

function SupplierSelected(): ReactElement {
  const { id } = Route.useParams();
  const search = Route.useSearch();
  const navigate = Route.useNavigate();
  return (
    <SuppliersPage
      selectedId={id}
      search={search}
      onSearchChange={(patch) => {
        void navigate({ search: (current) => ({ ...current, ...patch }), replace: true });
      }}
      onBack={() => {
        void navigate({ to: "/suppliers", search });
      }}
    />
  );
}
