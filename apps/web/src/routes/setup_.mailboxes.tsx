import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { createFileRoute } from "@tanstack/react-router";
import { useState, useEffect } from "react";

import { isApiError } from "@/api/client";
import { buttonClass } from "@/components/ui/button";
import { EmptyState, ErrorState, SkeletonRows } from "@/components/ui/states";
import { StatusDot } from "@/components/ui/status";
import { apiClient } from "@/lib/apiClient";
import { isAdmin, useRole } from "@/lib/auth";
import { formatTenantDateTime, useTenantTimezone } from "@/lib/tenantTime";

import { STATE_KEY } from "./integrations.mailbox.callback";

export const Route = createFileRoute("/setup_/mailboxes")({
  component: Mailboxes,
});

const MAILBOXES_KEY = ["mailboxes"] as const;

const SYNC_OFF = "Mailbox sync is off in this deployment.";

function isSyncOff(error: unknown): boolean {
  return isApiError(error) && error.type === "feature_disabled";
}

function message(error: unknown, fallback: string): string {
  if (!isApiError(error)) return fallback;
  if (isSyncOff(error)) return SYNC_OFF;
  return error.detail ?? error.title;
}

const FORWARDING_LINK = (
  <a className={buttonClass("secondary", "sm")} href="/setup/email">
    Use your forwarding address
  </a>
);

export function Mailboxes() {
  useEffect(() => {
    document.title = "Mailboxes · APRON";
  }, []);

  const admin = isAdmin(useRole());
  const timezone = useTenantTimezone();
  const queryClient = useQueryClient();
  const [selected, setSelected] = useState<string | null>(null);

  const mailboxes = useQuery({
    queryKey: MAILBOXES_KEY,
    queryFn: async () => {
      const { data } = await apiClient.GET("/mailboxes");
      return data ?? [];
    },
    retry: false,
  });

  const connect = useMutation({
    mutationFn: async () => {
      const { data } = await apiClient.POST("/mailboxes/connect", {
        body: { provider: "google" },
      });
      return data;
    },
    onSuccess: (data) => {
      if (data === undefined) return;
      // The web app checks this on the way back; the API takes the tenant from
      // the bearer token, so state is only a same-browser check.
      globalThis.sessionStorage.setItem(STATE_KEY, data.state);
      globalThis.location.href = data.auth_url;
    },
  });

  const disconnect = useMutation({
    mutationFn: async (id: string) => {
      await apiClient.DELETE("/mailboxes/{mailbox_id}", {
        params: { path: { mailbox_id: id } },
      });
    },
    onSuccess: () => queryClient.invalidateQueries({ queryKey: MAILBOXES_KEY }),
  });

  return (
    <div className="p-4 text-sm">
      <h1 className="text-base font-semibold">Mailboxes</h1>
      <p className="mt-2 max-w-2xl text-xs text-mut">
        APRON reads supplier quotes from one folder in a mailbox you connect.
        Access is read only. The Google consent screen names Nylas, the service
        APRON uses to read the folder.
      </p>

      {admin ? (
        <button
          type="button"
          className={`mt-4 ${buttonClass("primary")}`}
          disabled={connect.isPending}
          onClick={() => {
            connect.mutate();
          }}
        >
          Connect a Google mailbox
        </button>
      ) : (
        <p className="mt-4 text-xs text-mut">
          Connecting a mailbox: Admin only
        </p>
      )}
      {connect.isError && (
        <p role="alert" className="mt-2 text-xs text-mut">
          {message(connect.error, "The connect could not be started.")}
        </p>
      )}

      {mailboxes.isPending ? (
        <SkeletonRows label="Loading mailboxes" rows={2} columns={4} />
      ) : null}

      {mailboxes.isError && isSyncOff(mailboxes.error) ? (
        <EmptyState
          title={SYNC_OFF}
          reason="Supplier mail still reaches APRON when you forward it to your workspace address."
          actions={FORWARDING_LINK}
        />
      ) : null}
      {mailboxes.isError && !isSyncOff(mailboxes.error) ? (
        <ErrorState
          message={`Couldn't load mailboxes: ${message(mailboxes.error, "no answer from the API")}.`}
          stale={mailboxes.data !== undefined}
          onRetry={() => void mailboxes.refetch()}
        />
      ) : null}

      {mailboxes.data !== undefined && mailboxes.data.length === 0 && (
        <EmptyState
          title="No mailbox connected yet."
          reason="Once one is connected, APRON picks up supplier quotes from its folder by itself. Until then, forward them to your workspace address."
          actions={FORWARDING_LINK}
        />
      )}

      {mailboxes.data !== undefined && mailboxes.data.length > 0 && (
        <div
          className="mt-4 overflow-x-auto"
          tabIndex={0}
          aria-label="Mailboxes"
        >
          {/* Focusable so a keyboard can scroll the table sideways (axe scrollable-region-focusable). */}
          <table className="w-full max-w-4xl border-collapse text-xs">
            <thead>
              <tr className="border-b border-mut/40 text-left">
                <th className="py-2 pr-4 font-normal text-mut">Mailbox</th>
                <th className="py-2 pr-4 font-normal text-mut">Folder</th>
                <th className="py-2 pr-4 font-normal text-mut">Status</th>
                <th className="py-2 pr-4 font-normal text-mut">Last sync</th>
                <th className="py-2 font-normal text-mut" />
              </tr>
            </thead>
            <tbody>
              {mailboxes.data.map((mailbox) => (
                <tr key={mailbox.id} className="border-b border-mut/20">
                  <td className="py-2 pr-4">{mailbox.email_address}</td>
                  <td className="py-2 pr-4">
                    {admin ? (
                      <button
                        type="button"
                        className="underline"
                        onClick={() => {
                          setSelected(selected === mailbox.id ? null : mailbox.id);
                        }}
                      >
                        {mailbox.folder_name ?? "Choose a folder"}
                      </button>
                    ) : (
                      (mailbox.folder_name ?? "none chosen")
                    )}
                  </td>
                  <td className="py-2 pr-4">
                    <StatusDot
                      tone={
                        mailbox.status === "connected"
                          ? "ok"
                          : mailbox.status === "error"
                            ? "bad"
                            : "idle"
                      }
                    >
                      {mailbox.status.replaceAll("_", " ")}
                    </StatusDot>
                    {mailbox.last_error !== null && (
                      <span className="ml-1 text-mut">({mailbox.last_error})</span>
                    )}
                  </td>
                  <td className="whitespace-nowrap py-2 pr-4">
                    {mailbox.last_synced_at === null
                      ? "never"
                      : formatTenantDateTime(mailbox.last_synced_at, timezone)}
                  </td>
                  <td className="py-2">
                    {admin && (
                      <button
                        type="button"
                        className={buttonClass("danger", "sm")}
                        onClick={() => {
                          disconnect.mutate(mailbox.id);
                        }}
                      >
                        Disconnect
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {selected !== null && <FolderPicker mailboxId={selected} />}
    </div>
  );
}

function FolderPicker({ mailboxId }: { mailboxId: string }) {
  const queryClient = useQueryClient();
  const folders = useQuery({
    queryKey: ["mailbox-folders", mailboxId],
    queryFn: async () => {
      const { data } = await apiClient.GET("/mailboxes/{mailbox_id}/folders", {
        params: { path: { mailbox_id: mailboxId } },
      });
      return data ?? [];
    },
    retry: false,
  });

  const choose = useMutation({
    mutationFn: async (folder: { id: string; name: string }) => {
      await apiClient.PATCH("/mailboxes/{mailbox_id}", {
        params: { path: { mailbox_id: mailboxId } },
        body: { folder_id: folder.id, folder_name: folder.name },
      });
    },
    onSuccess: () => queryClient.invalidateQueries({ queryKey: MAILBOXES_KEY }),
  });

  if (folders.isPending)
    return <SkeletonRows label="Loading folders" rows={4} columns={1} />;
  if (folders.isError) {
    return (
      <ErrorState
        message={`Couldn't load the folders: ${message(folders.error, "no answer from the API")}.`}
        onRetry={() => void folders.refetch()}
      />
    );
  }
  if (folders.data.length === 0)
    return (
      <EmptyState
        title="No folders in this mailbox."
        reason="Create a folder for supplier mail in Gmail, then open this list again."
      />
    );

  return (
    <ul className="mt-4 max-w-md text-xs">
      {folders.data.map((folder) => (
        <li key={folder.id} className="border-b border-mut/20 py-2">
          <button
            type="button"
            className="underline"
            onClick={() => {
              choose.mutate(folder);
            }}
          >
            {folder.name}
          </button>
        </li>
      ))}
    </ul>
  );
}
