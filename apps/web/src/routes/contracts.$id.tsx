import { createFileRoute } from "@tanstack/react-router";
import type { ReactElement } from "react";

import { validateContractsSearch } from "@/components/contracts/ContractList";
import { ContractsPage } from "@/components/contracts/ContractsPage";

// A link to a contract opens the same list with that contract selected beside it.
export const Route = createFileRoute("/contracts/$id")({
  validateSearch: validateContractsSearch,
  component: ContractSelected,
});

function ContractSelected(): ReactElement {
  const { id } = Route.useParams();
  const search = Route.useSearch();
  const navigate = Route.useNavigate();
  return (
    <ContractsPage
      selectedId={id}
      search={search}
      onSearchChange={(patch) => {
        void navigate({ search: (current) => ({ ...current, ...patch }), replace: true });
      }}
      onBack={() => {
        void navigate({ to: "/contracts", search });
      }}
    />
  );
}
