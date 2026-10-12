import { useState } from "react";
import { createFileRoute, Link, useNavigate } from "@tanstack/react-router";

import type { components } from "@/api/types";
import { authButtonClass, authLinkClass, AuthPage } from "@/components/AuthPage";
import {
  ProvisionTenantForm,
  type ProvisionRequest,
} from "@/components/ProvisionTenantForm";
import { SignOutButton } from "@/components/SignOutButton";
import { Skeleton } from "@/components/ui/states";
import { apiClient } from "@/lib/apiClient";
import { authClient } from "@/lib/auth";
import { queryClient } from "@/lib/query";

type TenantProvisionRead = components["schemas"]["TenantProvisionRead"];

export const Route = createFileRoute("/provision")({
  component: Provision,
});

// The step after /create-organization: the owner picks the week-one settings and the API creates the
// tenant for the session's active organization. The API reads the organization from the verified JWT,
// never from this form; the name sent here is only the tenant's display name. A new tenant lands on
// Home, whose first-day state puts "Add documents" one click away.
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

  const footer = (
    <>
      <Link className={authLinkClass} to="/create-organization">
        Create a different organization
      </Link>
      <span aria-hidden="true">·</span>
      <SignOutButton />
    </>
  );

  if (alreadyProvisioned) {
    return (
      <AuthPage
        title={`${alreadyProvisioned.name} is set up`}
        intro={
          <span role="status">
            Nothing was changed. Base currency {alreadyProvisioned.base_currency}, region{" "}
            {alreadyProvisioned.region.toUpperCase()}, data kept {alreadyProvisioned.retention_days} days.
          </span>
        }
      >
        <Link className={authButtonClass()} to="/setup">
          Open Setup
        </Link>
      </AuthPage>
    );
  }

  if (organization.isPending) {
    return (
      <AuthPage title="Set up organization" footer={footer}>
        <div role="status" aria-label="Loading the organization" className="grid gap-3.5">
          {Array.from({ length: 3 }, (_, index) => (
            <Skeleton key={index} className="h-[38px] w-full rounded-lg" />
          ))}
        </div>
      </AuthPage>
    );
  }

  if (!organization.data) {
    return (
      <AuthPage
        title="Set up organization"
        intro="There is no active organization to set up. Create one first."
        footer={<SignOutButton />}
      >
        <Link className={authButtonClass()} to="/create-organization">
          Create organization
        </Link>
      </AuthPage>
    );
  }

  return (
    <AuthPage title={`Set up ${organization.data.name}`} footer={footer}>
      <ProvisionTenantForm organizationName={organization.data.name} onProvision={provision} />
    </AuthPage>
  );
}
