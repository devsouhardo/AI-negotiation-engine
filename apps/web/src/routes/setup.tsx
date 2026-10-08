import { useEffect } from "react";
import type { ReactElement } from "react";
import { createFileRoute } from "@tanstack/react-router";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";

import { PeoplePanel } from "@/components/PeoplePanel";
import type { InviteRole, PeopleActions } from "@/components/PeoplePanel";
import { SettingsForm } from "@/components/SettingsForm";
import { apiClient } from "@/lib/apiClient";
import { authClient, useRole, isAdmin } from "@/lib/auth";
import { isApiError } from "@/api/client";
import { OnboardingChecklist } from "@/components/OnboardingChecklist";
import type { ChecklistKey, ChecklistStatus } from "@/lib/checklist";
import type { SettingsDraft } from "@/lib/settings";

export const Route = createFileRoute("/setup")({
  component: Setup,
});

export function Setup(): ReactElement {
  const settings = useQuery({
    queryKey: ["settings"],
    queryFn: async () => {
      const { data } = await apiClient.GET("/settings", {});
      if (!data) throw new Error("No settings returned");
      return data;
    },
  });

  const role = useRole();
  const readOnly = !isAdmin(role);
  const queryClient = useQueryClient();

  const organization = authClient.useActiveOrganization();
  const session = authClient.useSession();
  const tenantName = organization.data?.name ?? "";

  const mutation = useMutation({
    mutationFn: async (patch: Partial<SettingsDraft>): Promise<void> => {
      const { data } = await apiClient.PUT("/settings", { body: patch });
      if (!data) throw new Error("No settings returned");
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["settings"] });
    },
    onError: (error) => {
      // refetch so the region control picks up the server-side lock
      if (isApiError(error) && error.type === "region_locked") {
        void queryClient.invalidateQueries({ queryKey: ["settings"] });
      }
    },
  });

  const checklistMutation = useMutation({
    mutationFn: async ({ key, status }: { key: ChecklistKey; status: ChecklistStatus }): Promise<void> => {
      const { data } = await apiClient.PUT("/settings", { body: { checklist: { [key]: status } } });
      if (!data) throw new Error("No settings returned");
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["settings"] });
    },
  });

  useEffect(() => {
    document.title = `Setup · ${tenantName}`;
  }, [tenantName]);

  if (settings.isPending) return <div className="p-4">Loading</div>;
  if (settings.isError) {
    // Settings are admin-read (issue 023); a buyer gets the 403 and this, not an error.
    if (isApiError(settings.error) && settings.error.status === 403)
      return (
        <div className="max-w-4xl">
          <h1 className="text-lg font-semibold mb-1">Setup</h1>
          <p className="text-xs text-mut">Admin only</p>
        </div>
      );
    return <div className="p-4 text-bad">{settings.error.message}</div>;
  }

  const members = organization.data?.members ?? [];
  const invitations = organization.data?.invitations ?? [];
  const organizationId = organization.data?.id;

  // The web never writes its own audit rows (client-reported audit is not trustworthy); the auth service audits
  // every one of these calls in its hooks. The organization client refetches get-full-organization after each
  // /organization/* call, so the list updates without a manual invalidate. Each action throws on an error so the
  // panel can show it.
  function throwOnError(result: { error: { message?: string | undefined } | null }): void {
    if (result.error) throw new Error(result.error.message ?? "The change could not be saved.");
  }
  const actions: PeopleActions = {
    invite: async (email: string, role: InviteRole, resend?: boolean) => {
      throwOnError(await authClient.organization.inviteMember({ email, role, organizationId, resend }));
    },
    cancel: async (invitationId: string) => {
      throwOnError(await authClient.organization.cancelInvitation({ invitationId }));
    },
    changeRole: async (memberId: string, role: InviteRole) => {
      throwOnError(await authClient.organization.updateMemberRole({ memberId, role, organizationId }));
    },
    remove: async (memberId: string) => {
      throwOnError(await authClient.organization.removeMember({ memberIdOrEmail: memberId, organizationId }));
    },
  };

  return (
    <div className="max-w-4xl">
      <h1 className="text-lg font-semibold mb-1">Setup</h1>
      <p className="text-xs text-mut mb-6">
        Week-1 decisions, captured once, before the first import. Region cannot
        change after ingestion.
      </p>

      <div className="space-y-6">
        <div className="border border-line p-4">
          <h2 className="font-semibold text-sm mb-4">Tenant</h2>
          <SettingsForm
            settings={settings.data}
            readOnly={readOnly}
            onSave={(patch) => mutation.mutateAsync(patch)}
          />
        </div>

        <div className="border border-line p-4">
          <h2 className="font-semibold text-sm mb-4">People</h2>
          <PeoplePanel
            members={members}
            invitations={invitations}
            currentUserId={session.data?.user.id}
            canManage={!readOnly}
            actions={actions}
          />
        </div>

        <div className="border border-line p-4">
          <h2 className="font-semibold text-sm mb-4">Onboarding checklist</h2>
          <OnboardingChecklist
            checklist={settings.data.checklist}
            canEdit={!readOnly}
            onMark={(key, status) => checklistMutation.mutateAsync({ key, status })}
          />
        </div>
      </div>
    </div>
  );
}
