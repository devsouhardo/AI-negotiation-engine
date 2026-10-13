import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { createFileRoute } from "@tanstack/react-router";
import { useState, useEffect } from "react";
import type { ReactElement } from "react";

import { isApiError } from "@/api/client";
import type { components } from "@/api/types";
import { CopyButton } from "@/components/email/CopyField";
import { MAILBOXES_KEY, isSyncOff, useConnectMailbox, useIngestAddress, useMailboxes } from "@/components/email/mail";
import { shortStamp } from "@/components/setup/SetupIndex";
import { buttonClass } from "@/components/ui/button";
import { EmptyState, ErrorState, SkeletonRows } from "@/components/ui/states";
import { StatusDot } from "@/components/ui/status";
import { apiClient } from "@/lib/apiClient";
import { isAdmin, useRole } from "@/lib/auth";
import { failureReason, refreshFailed } from "@/lib/staleNote";
import { useTenantTimezone } from "@/lib/tenantTime";

export const Route = createFileRoute("/setup_/mailboxes")({
  component: Mailboxes,
});

type Mailbox = components["schemas"]["MailboxOut"];

const SYNC_OFF = "Mailbox sync is off in this deployment.";

/** Mailboxes: connect a Google mailbox and pick the one folder APRON reads in it. */
export function Mailboxes(): ReactElement {
  useEffect(() => {
    document.title = "Mailboxes · APRON";
  }, []);

  const admin = isAdmin(useRole());
  const timezone = useTenantTimezone();
  const queryClient = useQueryClient();
  // The mailbox whose folder picker is open under the table.
  const [picking, setPicking] = useState<string | null>(null);

  const mailboxes = useMailboxes();
  const address = useIngestAddress();
  const connect = useConnectMailbox();
  const disconnect = useMutation({
    mutationFn: async (id: string) => {
      await apiClient.DELETE("/mailboxes/{mailbox_id}", { params: { path: { mailbox_id: id } } });
    },
    onSuccess: () => {
      setPicking(null);
      return queryClient.invalidateQueries({ queryKey: MAILBOXES_KEY });
    },
  });

  // The list says so up front (#797); a call answering feature_disabled says it too.
  const syncOff = mailboxes.data?.sync_enabled === false || isSyncOff(mailboxes.error) || isSyncOff(connect.error);
  const rows = mailboxes.data?.items;
  const forwardingAddress = address.data ?? null;
  const copyAddress = forwardingAddress === null ? null : <CopyButton value={forwardingAddress} label="Copy address" />;

  const connectButton = (size: "sm" | "md"): ReactElement => (
    <button
      type="button"
      className={buttonClass("primary", size)}
      disabled={connect.isPending}
      onClick={() => {
        connect.mutate();
      }}
    >
      Connect a Google mailbox
    </button>
  );

  let body: ReactElement;
  if (mailboxes.isPending) body = <SkeletonRows label="Loading mailboxes" rows={2} columns={4} />;
  else if (rows === undefined && !syncOff)
    body = (
      <ErrorState
        message={`Couldn't load mailboxes: ${failureReason(mailboxes.error)}.`}
        onRetry={() => void mailboxes.refetch()}
      />
    );
  else if (rows === undefined || rows.length === 0)
    body = syncOff ? (
      <EmptyState
        title={SYNC_OFF}
        reason="Supplier mail still reaches APRON when you forward it to your workspace address."
        actions={copyAddress}
      />
    ) : (
      <EmptyState
        title="No mailbox connected yet."
        reason={`Once one is connected, APRON picks up supplier quotes from its folder by itself. Until then, forward them to ${forwardingAddress ?? "your workspace address"}.`}
        actions={
          admin || copyAddress ? (
            <>
              {admin ? connectButton("sm") : null}
              {copyAddress}
            </>
          ) : undefined
        }
      />
    );
  else {
    const open = rows.find((mailbox) => mailbox.id === picking);
    body = (
      <>
        {mailboxes.isError && !syncOff ? (
          <ErrorState
            message={refreshFailed("mailboxes", mailboxes.error, mailboxes.dataUpdatedAt, timezone)}
            onRetry={() => void mailboxes.refetch()}
          />
        ) : null}
        {syncOff ? (
          <p className="mt-3 border-l-2 border-[#444] bg-sur px-2.5 py-2 text-mut">
            {SYNC_OFF} Forwarding still works.
          </p>
        ) : null}
        {/* Focusable so a keyboard can scroll the table sideways (axe scrollable-region-focusable). */}
        <div className="relative mt-4 overflow-x-auto" tabIndex={0} aria-label="Mailboxes">
          <table className="w-full border-collapse">
            <thead>
              <tr className="border-b border-line text-left text-[10.5px] text-dim">
                <th className="py-1.5 pr-2.5 font-medium">Mailbox</th>
                <th className="py-1.5 pr-2.5 font-medium">Folder APRON reads</th>
                <th className="py-1.5 pr-2.5 font-medium">Status</th>
                <th className="py-1.5 pr-2.5 font-medium">Last sync</th>
                <th className="py-1.5 font-medium">
                  <span className="sr-only">Action</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {rows.map((mailbox) => (
                <MailboxRow
                  key={mailbox.id}
                  mailbox={mailbox}
                  admin={admin}
                  picking={picking === mailbox.id}
                  timezone={timezone}
                  onPick={() => {
                    setPicking(picking === mailbox.id ? null : mailbox.id);
                  }}
                  onReconnect={() => {
                    connect.mutate();
                  }}
                  onDisconnect={() => {
                    disconnect.mutate(mailbox.id);
                  }}
                  busy={connect.isPending || disconnect.isPending}
                />
              ))}
            </tbody>
          </table>
        </div>
        {disconnect.isError ? (
          <p role="alert" className="mt-2 text-bad">
            Couldn't disconnect: {failureReason(disconnect.error)}.
          </p>
        ) : null}
        {open === undefined ? null : (
          <FolderPicker
            mailbox={open}
            onDone={() => {
              setPicking(null);
            }}
          />
        )}
      </>
    );
  }

  return (
    <div className="max-w-5xl text-xs">
      <div className="flex flex-wrap items-end justify-between gap-x-4 gap-y-2">
        <div className="max-w-2xl">
          <h1 className="text-lg font-semibold">Mailboxes</h1>
          <p className="mt-0.5 text-mut">
            APRON reads supplier quotes from one folder in a mailbox you connect. Read only. Google&apos;s consent
            screen names Nylas, the service APRON uses to read it.
          </p>
        </div>
        {admin && rows !== undefined && rows.length > 0 && !syncOff ? connectButton("md") : null}
      </div>
      {admin ? null : <p className="mt-3 text-mut">Only an admin can connect a mailbox or change its folder.</p>}
      {connect.isError && !syncOff ? (
        <p role="alert" className="mt-3 text-bad">
          {isApiError(connect.error)
            ? (connect.error.detail ?? connect.error.title)
            : "The connect could not be started."}
        </p>
      ) : null}
      {body}
    </div>
  );
}

function MailboxRow({
  mailbox,
  admin,
  picking,
  timezone,
  busy,
  onPick,
  onReconnect,
  onDisconnect,
}: {
  mailbox: Mailbox;
  admin: boolean;
  picking: boolean;
  timezone: string | undefined;
  busy: boolean;
  onPick: () => void;
  onReconnect: () => void;
  onDisconnect: () => void;
}): ReactElement {
  const connected = mailbox.status === "connected";
  return (
    <tr className="border-b border-line/50 align-top">
      <td className="py-2 pr-2.5">{mailbox.email_address}</td>
      <td className="py-2 pr-2.5">
        {admin && connected ? (
          <button
            type="button"
            aria-expanded={picking}
            onClick={onPick}
            className="inline-flex items-center gap-2 rounded-md border border-line px-2 py-0.5 text-[11.5px] hover:border-fg"
          >
            {mailbox.folder_name ?? "Choose a folder"}
            <span aria-hidden="true" className="text-dim">
              ▾
            </span>
          </button>
        ) : (
          (mailbox.folder_name ?? <span className="text-dim">none chosen</span>)
        )}
      </td>
      <td className="py-2 pr-2.5">
        {connected ? (
          <StatusDot tone="ok">Connected</StatusDot>
        ) : (
          <>
            <StatusDot tone="bad">Error</StatusDot>
            {mailbox.last_error === null ? null : <span className="ml-2 text-mut">{mailbox.last_error}</span>}
          </>
        )}
      </td>
      <td className="whitespace-nowrap py-2 pr-2.5 text-mut">
        {mailbox.last_synced_at === null ? "never" : shortStamp(mailbox.last_synced_at, timezone)}
      </td>
      <td className="whitespace-nowrap py-2 text-right">
        {!admin ? null : connected ? (
          <button type="button" className={buttonClass("danger", "sm")} disabled={busy} onClick={onDisconnect}>
            Disconnect
          </button>
        ) : (
          <button type="button" className={buttonClass("secondary", "sm")} disabled={busy} onClick={onReconnect}>
            Reconnect
          </button>
        )}
      </td>
    </tr>
  );
}

/** Opens in place under the table: the mailbox's folders, one of which APRON reads. */
function FolderPicker({ mailbox, onDone }: { mailbox: Mailbox; onDone: () => void }): ReactElement {
  const queryClient = useQueryClient();
  const folders = useQuery({
    queryKey: ["mailbox-folders", mailbox.id],
    queryFn: async () => {
      const { data } = await apiClient.GET("/mailboxes/{mailbox_id}/folders", {
        params: { path: { mailbox_id: mailbox.id } },
      });
      return data ?? [];
    },
    retry: false,
  });

  const choose = useMutation({
    mutationFn: async (folder: { id: string; name: string }) => {
      await apiClient.PATCH("/mailboxes/{mailbox_id}", {
        params: { path: { mailbox_id: mailbox.id } },
        body: { folder_id: folder.id, folder_name: folder.name },
      });
    },
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: MAILBOXES_KEY });
      onDone();
    },
  });

  let list: ReactElement;
  if (folders.isPending) list = <SkeletonRows label="Loading folders" rows={4} columns={1} />;
  else if (folders.isError)
    list = (
      <ErrorState
        message={`Couldn't load the folders: ${isSyncOff(folders.error) ? SYNC_OFF : failureReason(folders.error)}.`}
        onRetry={() => void folders.refetch()}
      />
    );
  else if (folders.data.length === 0)
    list = (
      <EmptyState
        title="No folders in this mailbox."
        reason="Create a folder for supplier mail in Gmail, then open this list again."
      />
    );
  else
    list = (
      <ul>
        {folders.data.map((folder) => {
          const chosen = folder.id === mailbox.folder_id;
          return (
            <li key={folder.id} className="border-b border-line/50 last:border-b-0">
              <button
                type="button"
                aria-pressed={chosen}
                disabled={choose.isPending}
                onClick={() => {
                  if (!chosen) choose.mutate(folder);
                }}
                className="flex w-full items-center gap-2 py-1.5 text-left text-mut hover:text-fg aria-pressed:text-fg"
              >
                <span
                  aria-hidden="true"
                  className={`grid size-4 shrink-0 place-items-center rounded border-[1.5px] text-[10px] ${chosen ? "border-ok text-ok" : "border-[#3a3a3a]"}`}
                >
                  {chosen ? "✓" : ""}
                </span>
                {folder.name}
                {chosen ? <span className="ml-auto text-dim">chosen</span> : null}
              </button>
            </li>
          );
        })}
      </ul>
    );

  return (
    <div
      role="group"
      aria-labelledby="folder-picker-heading"
      className="mt-3.5 max-w-[420px] rounded-[10px] border border-line px-3.5 py-3"
    >
      <div className="mb-1.5 flex items-baseline justify-between gap-3">
        <h2 id="folder-picker-heading" className="text-[12.5px] font-semibold">
          Pick the folder APRON reads
        </h2>
        <span className="text-[11px] text-dim">only this one</span>
      </div>
      {list}
      {choose.isError ? (
        <p role="alert" className="mt-2 text-bad">
          Couldn't save the folder: {failureReason(choose.error)}.
        </p>
      ) : null}
    </div>
  );
}
