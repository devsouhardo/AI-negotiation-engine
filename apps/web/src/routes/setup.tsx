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
import { EmptyState, ErrorState, Skeleton } from "@/components/ui/states";
import type { ChecklistKey, ChecklistStatus } from "@/lib/checklist";
import type { SettingsDraft } from "@/lib/settings";

function SetupHeading(): ReactElement {
  return (
    <>
      <h1 className="text-lg font-semibold mb-1">Setup</h1>
      <p className="text-xs text-mut mb-6">
        Decide these once, before the first import. The data region locks as
        soon as the first document arrives.
      </p>
    </>
  );
}

/** The three panels in shape: the settings form, people, the checklist. */
function SetupSkeleton(): ReactElement {
  return (
    <div role="status" aria-label="Loading setup" className="space-y-6">
      {[8, 3, 10].map((rows, panel) => (
        <div key={panel} className="border border-line p-4">
          <Skeleton className="mb-4 h-3 w-24" />
          {Array.from({ length: rows }, (_, row) => (
            <Skeleton key={row} className="mt-3 h-2.5 w-2/3" />
          ))}
        </div>
      ))}
    </div>
  );
}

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

  if (settings.isPending)
    return (
      <div className="max-w-4xl">
        <SetupHeading />
        <SetupSkeleton />
      </div>
    );
  if (settings.isError && settings.data === undefined) {
    // Settings are admin-read (issue 023); a buyer gets the 403 and this, not an error.
    if (isApiError(settings.error) && settings.error.status === 403)
      return (
        <div className="max-w-4xl">
          <SetupHeading />
          <EmptyState
            title="Admin only"
            reason="Workspace settings, people and the onboarding checklist are managed by an admin. Ask one to change them."
          />
        </div>
      );
    return (
      <div className="max-w-4xl">
        <SetupHeading />
        <ErrorState
          message={`Couldn't load the settings: ${settings.error.message}.`}
          onRetry={() => void settings.refetch()}
        />
      </div>
    );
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
      <SetupHeading />
      {settings.isError ? (
        <ErrorState
          message={`Couldn't refresh the settings: ${settings.error.message}.`}
          stale
          onRetry={() => void settings.refetch()}
        />
      ) : null}

      <div className="space-y-6">
        <div className="border border-line p-4">
          <h2 className="font-semibold text-sm mb-4">Workspace</h2>
          <SettingsForm
            // Re-seed the form when the server's values change, e.g. fresh data replacing a
            // cached copy restored on reload.
            key={JSON.stringify(settings.data)}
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
