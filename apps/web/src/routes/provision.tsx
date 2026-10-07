import { useState } from "react";
import { createFileRoute, Link, useNavigate } from "@tanstack/react-router";

import type { components } from "@/api/types";
import { authLinkClass, AuthPage } from "@/components/AuthPage";
import {
  ProvisionTenantForm,
  type ProvisionRequest,
} from "@/components/ProvisionTenantForm";
import { SignOutButton } from "@/components/SignOutButton";
import { apiClient } from "@/lib/apiClient";
import { authClient } from "@/lib/auth";
import { queryClient } from "@/lib/query";

type TenantProvisionRead = components["schemas"]["TenantProvisionRead"];

export const Route = createFileRoute("/provision")({
  component: Provision,
});

// The step after /create-organization: the owner picks the week-one settings and the API creates the
// tenant for the session's active organization. The API reads the organization from the verified JWT,
// never from this form; the name sent here is only the tenant's display name.
export function Provision() {
  const navigate = useNavigate();
  const organization = authClient.useActiveOrganization();
  const [alreadyProvisioned, setAlreadyProvisioned] =
    useState<TenantProvisionRead | null>(null);

  async function provision(body: ProvisionRequest): Promise<void> {
    const { data } = await apiClient.POST("/tenant/provision", { body });
    // Anything read while the tenant did not exist was a 403; read it again.
    await queryClient.invalidateQueries();
    if (data && !data.created) {
      setAlreadyProvisioned(data);
      return;
    }
    await navigate({ to: "/" });
  }

  return (
    <AuthPage
      title="Set up organization"
      footer={
        <div className="flex items-center gap-3">
          <Link className={authLinkClass} to="/create-organization">
            Create a different organization
          </Link>
          <SignOutButton />
        </div>
      }
    >
      {alreadyProvisioned ? (
        <div role="status" className="grid gap-3 text-xs text-mut">
          <p className="text-fg">
            This organization is already set up. Nothing was changed.
          </p>
          <p>
            Base currency {alreadyProvisioned.base_currency}, region{" "}
            {alreadyProvisioned.region.toUpperCase()}, retention{" "}
            {alreadyProvisioned.retention_days} days
          </p>
          <div>
            <Link
              className="inline-block border border-fg px-3 py-2 text-xs text-fg hover:bg-fg hover:text-bg"
              to="/setup"
            >
              Open setup
            </Link>
          </div>
        </div>
      ) : organization.isPending ? (
        <p role="status" className="text-xs text-mut">
          Loading
        </p>
      ) : organization.data ? (
        <ProvisionTenantForm
          organizationName={organization.data.name}
          onProvision={provision}
        />
      ) : (
        <p className="text-xs text-mut">
          No active organization. Create one first.
        </p>
      )}
    </AuthPage>
  );
}
