import { createFileRoute } from "@tanstack/react-router";
import type { ReactElement } from "react";

import { validateContractsSearch } from "@/components/contracts/ContractList";
import { ContractsPage } from "@/components/contracts/ContractsPage";

export const Route = createFileRoute("/contracts/")({
  validateSearch: validateContractsSearch,
  component: ContractsIndex,
});

function ContractsIndex(): ReactElement {
  const search = Route.useSearch();
  const navigate = Route.useNavigate();
  return (
    <ContractsPage
      selectedId={undefined}
      search={search}
      onSearchChange={(patch) => {
        void navigate({ search: (current) => ({ ...current, ...patch }), replace: true });
      }}
      onBack={() => undefined}
    />
  );
}
