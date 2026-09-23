import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { createFileRoute } from "@tanstack/react-router";
import { useEffect, useState } from "react";
import type { ReactElement } from "react";

import { isApiError } from "@/api/client";
import type { components } from "@/api/types";
import { DigestFrame } from "@/components/digest/DigestFrame";
import { DigestSettings } from "@/components/digest/DigestSettings";
import { apiClient } from "@/lib/apiClient";
import { isAdmin, useRole } from "@/lib/auth";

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

export function DigestPage(): ReactElement {
  const role = useRole();
  const queryClient = useQueryClient();
  const [sendTestState, setSendTestState] = useState<string | null>(null);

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
    // Optimistic: the checkbox is controlled, so it must flip on the click, not on the response.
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
    onSuccess: (sent) => {
      setSendTestState(`Sent to ${sent.to}`);
    },
    onError: (error) => {
      setSendTestState(errorTitle(error, "The test digest could not be sent"));
    },
  });

  useEffect(() => {
    document.title = "Weekly digest · APRON";
  }, []);

  return (
    <div className="max-w-4xl">
      <h1 className="text-lg font-semibold mb-1">Weekly digest</h1>
      <p className="text-xs text-mut mb-4">
        Sent Monday 07:00 to each buyer's own inbox. A message to Ledgercross's user, so
        outside supplier-facing controls. This preview is exactly what the job sends you.
      </p>
      <div className="border border-line p-4 mb-6">
        {settingsQuery.isPending ? <p className="text-xs text-mut">Loading settings</p> : null}
        {settingsQuery.isError ? (
          <p role="alert" className="text-xs text-bad">
            {errorTitle(settingsQuery.error, "Digest settings could not be loaded")}
          </p>
        ) : null}
        {settingsQuery.data ? (
          <DigestSettings
            settings={settingsQuery.data}
            isAdmin={isAdmin(role)}
            onOptOut={(value) => {
              optOutMutation.mutate(value);
            }}
            onSendTest={() => {
              sendTestMutation.mutate();
            }}
            sendTestState={sendTestState}
          />
        ) : null}
        {optOutMutation.isError ? (
          <p role="alert" className="text-xs text-bad mt-2">
            {errorTitle(optOutMutation.error, "The setting could not be saved")}
          </p>
        ) : null}
      </div>
      {previewQuery.isPending ? <p className="text-xs text-mut">Building the preview</p> : null}
      {previewQuery.isError ? (
        <p role="alert" className="text-xs text-bad">
          {errorTitle(previewQuery.error, "The preview could not be built")}
        </p>
      ) : null}
      {previewQuery.data ? <DigestFrame preview={previewQuery.data} /> : null}
    </div>
  );
}
