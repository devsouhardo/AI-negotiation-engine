import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { createFileRoute } from "@tanstack/react-router";
import { useEffect, useState } from "react";
import type { ReactElement } from "react";

import { isApiError } from "@/api/client";
import type { components } from "@/api/types";
import { DigestFrame, DigestFrameSkeleton } from "@/components/digest/DigestFrame";
import { DigestSettings, type SendTestState } from "@/components/digest/DigestSettings";
import { ErrorState, Skeleton } from "@/components/ui/states";
import { apiClient } from "@/lib/apiClient";
import { isAdmin, useRole } from "@/lib/auth";
import { failureReason, loadedClock, refreshFailed } from "@/lib/staleNote";
import { useTenantTimezone } from "@/lib/tenantTime";

type Preview = components["schemas"]["DigestPreviewOut"];
type Settings = components["schemas"]["DigestSettingsOut"];

export const Route = createFileRoute("/digest")({
  component: DigestPage,
});

function errorTitle(error: unknown, fallback: string): string {
  if (isApiError(error)) return error.title;
  if (error instanceof Error && error.message.trim() !== "") return error.message;
  return fallback;
}

/** Weekly digest: your own switch and test send beside a preview that reads like the email. */
export function DigestPage(): ReactElement {
  const role = useRole();
  const timezone = useTenantTimezone();
  const queryClient = useQueryClient();
  const [sendTestState, setSendTestState] = useState<SendTestState>(null);

  const previewQuery = useQuery({
    queryKey: ["digest-preview"],
    queryFn: async (): Promise<Preview> => {
      const { data } = await apiClient.GET("/digest/preview/json");
      if (data === undefined) throw new Error("The API returned no preview");
      return data;
    },
  });

  const settingsQuery = useQuery({
    queryKey: ["digest-settings"],
    queryFn: async (): Promise<Settings> => {
      const { data } = await apiClient.GET("/me/digest");
      if (data === undefined) throw new Error("The API returned no digest settings");
      return data;
    },
  });

  const optOutMutation = useMutation({
    mutationFn: async (digestOptOut: boolean) => {
      const { data } = await apiClient.PUT("/me/digest", {
        body: { digest_opt_out: digestOptOut },
      });
      if (data === undefined) throw new Error("The API returned no digest settings");
      return data;
    },
    // Optimistic: the note under the switch follows the click, not the response.
    onMutate: (digestOptOut) => {
      const previous = queryClient.getQueryData<Settings>(["digest-settings"]);
      if (previous !== undefined) {
        queryClient.setQueryData<Settings>(["digest-settings"], {
          ...previous,
          digest_opt_out: digestOptOut,
        });
      }
      return { previous };
    },
    onSuccess: (saved) => {
      queryClient.setQueryData(["digest-settings"], saved);
    },
    onError: (_error, _value, context) => {
      if (context?.previous !== undefined) {
        queryClient.setQueryData(["digest-settings"], context.previous);
      }
    },
  });

  const sendTestMutation = useMutation({
    mutationFn: async () => {
      const { data } = await apiClient.POST("/digest/send-test");
      if (data === undefined) throw new Error("The API returned no send result");
      return data;
    },
    onSuccess: () => {
      setSendTestState({ tone: "ok", text: `Sent at ${loadedClock(Date.now(), timezone)}` });
    },
    onError: (error) => {
      setSendTestState({ tone: "bad", text: errorTitle(error, "The test digest could not be sent") });
    },
  });

  useEffect(() => {
    document.title = "Weekly digest · APRON";
  }, []);

  return (
    <section aria-labelledby="digest-heading" className="max-w-5xl">
      <h1 id="digest-heading" className="text-lg font-semibold">
        Weekly digest
      </h1>
      <p className="mt-0.5 text-xs text-mut">
        Every Monday at 07:00 each buyer gets this in their own inbox. It never goes to a supplier.
      </p>
      <div className="mt-4 grid items-start gap-4 md:grid-cols-[300px_minmax(0,1fr)]">
        <div className="rounded-[10px] border border-line px-3.5 py-3">
          {settingsQuery.isError ? (
            <ErrorState
              message={
                settingsQuery.data === undefined
                  ? `Couldn't load your digest settings: ${failureReason(settingsQuery.error)}.`
                  : refreshFailed("your digest settings", settingsQuery.error, settingsQuery.dataUpdatedAt, timezone)
              }
              onRetry={() => void settingsQuery.refetch()}
            />
          ) : null}
          {settingsQuery.isPending ? (
            <div role="status" aria-label="Loading your digest settings" className="grid gap-2">
              <Skeleton className="h-2.5 w-3/5" />
              <Skeleton className="h-2 w-4/5" />
            </div>
          ) : null}
          {settingsQuery.data ? (
            <DigestSettings
              settings={settingsQuery.data}
              isAdmin={isAdmin(role)}
              timezone={timezone}
              onReceive={(receive) => {
                optOutMutation.mutate(!receive);
              }}
              onSendTest={() => {
                sendTestMutation.mutate();
              }}
              sending={sendTestMutation.isPending}
              sendTestState={sendTestState}
            />
          ) : null}
          {optOutMutation.isError ? (
            <p role="alert" className="mt-2 text-xs text-bad">
              {errorTitle(optOutMutation.error, "The setting could not be saved")}
            </p>
          ) : null}
        </div>

        <div className="min-w-0">
          {previewQuery.isError ? (
            <div className="mb-2.5">
              <ErrorState
                message={
                  previewQuery.data === undefined
                    ? `Couldn't build the preview: ${failureReason(previewQuery.error)}.`
                    : `Couldn't rebuild the preview: ${failureReason(previewQuery.error)}. Showing the one built at ${loadedClock(previewQuery.dataUpdatedAt, timezone)}.`
                }
                onRetry={() => void previewQuery.refetch()}
              />
            </div>
          ) : null}
          {previewQuery.isPending ? <DigestFrameSkeleton /> : null}
          {previewQuery.data ? <DigestFrame preview={previewQuery.data} /> : null}
        </div>
      </div>
    </section>
  );
}
