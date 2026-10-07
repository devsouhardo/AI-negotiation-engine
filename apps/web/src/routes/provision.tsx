import { createFileRoute, Link, useNavigate } from "@tanstack/react-router";

import { authLinkClass, AuthPage } from "@/components/AuthPage";
import {
  ProvisionTenantForm,
  type ProvisionRequest,
} from "@/components/ProvisionTenantForm";
import { apiClient } from "@/lib/apiClient";
import { authClient } from "@/lib/auth";
import { queryClient } from "@/lib/query";

export const Route = createFileRoute("/provision")({
  component: Provision,
});

// The step after /create-organization: the owner picks the week-one settings and the API creates the
// tenant for the session's active organization. The API reads the organization from the verified JWT,
// never from this form; the name sent here is only the tenant's display name.
export function Provision() {
  const navigate = useNavigate();
  const organization = authClient.useActiveOrganization();

  async function provision(body: ProvisionRequest): Promise<void> {
    await apiClient.POST("/tenant/provision", { body });
    // Anything read while the tenant did not exist was a 403; read it again.
    await queryClient.invalidateQueries();
    await navigate({ to: "/" });
  }

  return (
    <AuthPage
      title="Set up organization"
      footer={
        <Link className={authLinkClass} to="/create-organization">
          Create a different organization
        </Link>
      }
    >
      {organization.isPending ? (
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
