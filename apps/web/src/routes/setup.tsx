import { useEffect } from "react";
import type { ReactElement } from "react";
import { createFileRoute } from "@tanstack/react-router";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";

import { SettingsForm } from "@/components/SettingsForm";
import { apiClient } from "@/lib/apiClient";
import { authClient, useRole, isAdmin } from "@/lib/auth";
import { isApiError } from "@/api/client";
import { checklistStatus } from "@/lib/checklist";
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
  const checklist = checklistStatus(settings.data);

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
          <div className="space-y-2 text-xs">
            {members.map((member) => (
              <div key={member.id} className="flex justify-between">
                <span>{member.user.name || member.user.email}</span>
                <span className="text-mut">
                  {member.role === "owner" || member.role === "admin"
                    ? "admin: approves High risk, edits policy"
                    : "buyer: reviews, drafts, sends, approves Medium"}
                </span>
              </div>
            ))}
            {invitations.map((invitation) => (
              <div key={invitation.email} className="flex justify-between">
                <span className="text-mut">{invitation.email}</span>
                <span className="text-dim">invited</span>
              </div>
            ))}
          </div>
        </div>

        <div className="border border-line p-4">
          <h2 className="font-semibold text-sm mb-4">Onboarding checklist</h2>
          <ul className="space-y-1 text-xs">
            {checklist.map((row) => (
              <li key={row.key}>
                {row.label}:{" "}
                <span className="text-mut">
                  {row.status === "done" ? "done" : "pending, not blocking"}
                </span>
              </li>
            ))}
          </ul>
        </div>
      </div>
    </div>
  );
}
