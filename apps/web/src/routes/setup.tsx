import { useEffect } from "react";
import type { ReactElement, ReactNode } from "react";
import { createFileRoute, Link } from "@tanstack/react-router";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";

import { isApiError } from "@/api/client";
import { OnboardingChecklist } from "@/components/OnboardingChecklist";
import { PeoplePanel } from "@/components/PeoplePanel";
import type { InviteRole, PeopleActions } from "@/components/PeoplePanel";
import { SettingsForm } from "@/components/SettingsForm";
import { SetupColumns, settingsQuery, shortStamp } from "@/components/setup/SetupIndex";
import { buttonClass } from "@/components/ui/button";
import { EmptyState, ErrorState, Skeleton } from "@/components/ui/states";
import { apiClient } from "@/lib/apiClient";
import { authClient, useRole, isAdmin } from "@/lib/auth";
import { CHECKLIST_ROWS, checklistStatus } from "@/lib/checklist";
import type { ChecklistKey, ChecklistStatus } from "@/lib/checklist";
import type { SettingsDraft } from "@/lib/settings";
import { failureReason, refreshFailed } from "@/lib/staleNote";

export const Route = createFileRoute("/setup")({
  component: Setup,
});

// Better Auth's codes for an invitation that cannot go out, in this screen's words.
const AUTH_MESSAGES: Partial<Record<string, string>> = {
  USER_IS_ALREADY_A_MEMBER_OF_THIS_ORGANIZATION: "This person is already a member.",
  USER_IS_ALREADY_INVITED_TO_THIS_ORGANIZATION: "This person is already invited. Resend their invitation instead.",
};

function SetupHeading({ note }: { note?: string }): ReactElement {
  return (
    <div className="flex flex-wrap items-end justify-between gap-x-4 gap-y-1">
      <div>
        <h1 className="text-lg font-semibold">Setup</h1>
        <p className="mt-0.5 text-xs text-mut">
          Decide these once, before the first import. The data region locks when the first document arrives.
        </p>
      </div>
      {note === undefined ? null : <p className="text-xs text-dim">{note}</p>}
    </div>
  );
}

function Section({ id, title, note, children }: { id: string; title: string; note: string; children: ReactNode }): ReactElement {
  return (
    <section id={id} aria-labelledby={`${id}-heading`} className="mt-6 scroll-mt-4">
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-0.5 border-b border-line pb-1.5">
        <h2 id={`${id}-heading`} className="text-[12.5px] font-semibold">
          {title}
        </h2>
        <p className="text-[11px] text-dim">{note}</p>
      </div>
      {children}
    </section>
  );
}

/** The workspace rows in shape: a name and a control per row. */
function SetupSkeleton(): ReactElement {
  return (
    <div role="status" aria-label="Loading setup">
      {Array.from({ length: 6 }, (_, row) => (
        <div key={row} className="grid gap-[18px] border-b border-line/50 py-3.5 md:grid-cols-[190px_minmax(0,1fr)]">
          <Skeleton className="h-2.5 w-3/4" />
          <Skeleton className="h-2.5 w-1/2" />
        </div>
      ))}
    </div>
  );
}

/** Setup: workspace settings, people and onboarding on one page, with Supplier email beside them in the index. */
export function Setup(): ReactElement {
  const settings = useQuery(settingsQuery);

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
      void queryClient.invalidateQueries({ queryKey: settingsQuery.queryKey });
    },
    onError: (error) => {
      // refetch so the region control picks up the server-side lock
      if (isApiError(error) && error.type === "region_locked") {
        void queryClient.invalidateQueries({ queryKey: settingsQuery.queryKey });
      }
    },
  });

  const checklistMutation = useMutation({
    mutationFn: async ({ key, status }: { key: ChecklistKey; status: ChecklistStatus }): Promise<void> => {
      const { data } = await apiClient.PUT("/settings", { body: { checklist: { [key]: status } } });
      if (!data) throw new Error("No settings returned");
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: settingsQuery.queryKey });
    },
  });

  useEffect(() => {
    document.title = `Setup · ${tenantName}`;
  }, [tenantName]);

  if (settings.isPending)
    return (
      <div className="max-w-5xl">
        <SetupHeading />
        <SetupColumns>
          <SetupSkeleton />
        </SetupColumns>
      </div>
    );
  if (settings.isError && settings.data === undefined) {
    // Settings are admin-read (issue 023); a buyer gets the 403 and this, not an error.
    if (isApiError(settings.error) && settings.error.status === 403)
      return (
        <div className="max-w-5xl">
          <SetupHeading />
          <EmptyState
            title="Admin only"
            reason="Workspace settings, people and the onboarding checklist are managed by an admin. Ask one to change them."
            actions={
              <Link to="/setup/email" className={buttonClass("secondary", "sm")}>
                Supplier email
              </Link>
            }
          />
        </div>
      );
    return (
      <div className="max-w-5xl">
        <SetupHeading />
        <SetupColumns>
          <ErrorState
            message={`Couldn't load the settings: ${failureReason(settings.error)}.`}
            onRetry={() => void settings.refetch()}
          />
        </SetupColumns>
      </div>
    );
  }

  const timezone = settings.data.timezone;
  const done = checklistStatus(settings.data.checklist).filter((row) => row.status === "done").length;

  // The web never writes its own audit rows (client-reported audit is not trustworthy); the auth service audits
  // every one of these calls in its hooks. The organization client refetches get-full-organization after each
  // /organization/* call, so the list updates without a manual invalidate. Each action throws on an error so the
  // panel can show it.
  function throwOnError(result: { error: { code?: string | undefined; message?: string | undefined } | null }): void {
    if (result.error)
      throw new Error(
        AUTH_MESSAGES[result.error.code ?? ""] ?? result.error.message ?? "The change could not be saved.",
      );
  }
  const organizationId = organization.data?.id;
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
    <div className="max-w-5xl">
      <SetupHeading note={`Saved ${shortStamp(settings.data.updated_at, timezone)}`} />
      <SetupColumns>
        {settings.isError ? (
          <ErrorState
            message={refreshFailed("the settings", settings.error, settings.dataUpdatedAt, timezone)}
            onRetry={() => void settings.refetch()}
          />
        ) : null}

        <section id="workspace" aria-labelledby="workspace-heading" className="scroll-mt-4">
          <h2 id="workspace-heading" className="sr-only">
            Workspace
          </h2>
          <SettingsForm settings={settings.data} readOnly={readOnly} onSave={(patch) => mutation.mutateAsync(patch)} />
        </section>

        <Section
          id="people"
          title="People"
          note="Admin: approves high risk, edits policy. Buyer: reviews, drafts, approves medium risk."
        >
          <PeoplePanel
            members={organization.data?.members ?? []}
            invitations={organization.data?.invitations ?? []}
            currentUserId={session.data?.user.id}
            canManage={!readOnly}
            actions={actions}
            timezone={timezone}
          />
        </Section>

        <Section
          id="onboarding"
          title="Onboarding"
          note={`${done.toString()} of ${CHECKLIST_ROWS.length.toString()} done · none of these block work`}
        >
          <OnboardingChecklist
            checklist={settings.data.checklist}
            canEdit={!readOnly}
            onMark={(key, status) => checklistMutation.mutateAsync({ key, status })}
          />
        </Section>
      </SetupColumns>
    </div>
  );
}
