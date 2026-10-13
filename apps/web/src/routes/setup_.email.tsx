import { useEffect } from "react";
import { useQuery } from "@tanstack/react-query";
import { createFileRoute, Link } from "@tanstack/react-router";
import type { ReactElement, ReactNode } from "react";

import { isApiError } from "@/api/client";
import { CopyButton } from "@/components/email/CopyField";
import { isSyncOff, useConnectMailbox, useIngestAddress, useMailboxes } from "@/components/email/mail";
import { TierRow, type TierRowProps } from "@/components/email/TierRow";
import { SetupColumns, shortStamp } from "@/components/setup/SetupIndex";
import { buttonClass, type ButtonVariant } from "@/components/ui/button";
import { Skeleton, SkeletonRows } from "@/components/ui/states";
import { apiClient } from "@/lib/apiClient";
import { isAdmin, useRole } from "@/lib/auth";
import { failureReason } from "@/lib/staleNote";
import { useTenantTimezone } from "@/lib/tenantTime";

export const Route = createFileRoute("/setup_/email")({
  component: SetupEmail,
});

// docs/integrations/it-guide.md; a build from another repository or with a public copy of the
// guide sets VITE_IT_GUIDE_URL (docs/runbooks/handover.md). Blank means unset.
const IT_GUIDE_URL =
  import.meta.env.VITE_IT_GUIDE_URL ||
  "https://github.com/ledgercross-team/APRON/blob/main/docs/integrations/it-guide.md";

type Way = Omit<TierRowProps, "order">;

/** Supplier email: the forwarding address first, then each way supplier mail can reach APRON, in order. */
export function SetupEmail(): ReactElement {
  useEffect(() => {
    document.title = "Supplier email · APRON";
  }, []);

  const admin = isAdmin(useRole());
  const timezone = useTenantTimezone();
  const address = useIngestAddress();
  const mailboxes = useMailboxes();
  const connect = useConnectMailbox();
  const stats = useQuery({
    queryKey: ["ingest-stats"],
    queryFn: async () => {
      const { data } = await apiClient.GET("/ingest/stats");
      return data ?? null;
    },
    retry: false,
  });

  // The list says so up front (#797); a call answering feature_disabled says it too.
  const syncOff = mailboxes.data?.sync_enabled === false || isSyncOff(mailboxes.error) || isSyncOff(connect.error);
  const loading = address.isPending && mailboxes.isPending && stats.isPending;

  // Connect starts the Google consent flow; the same button reconnects a broken mailbox.
  const connectButton = (label: string, variant: ButtonVariant): ReactElement | undefined =>
    admin ? (
      <button
        type="button"
        className={buttonClass(variant, "sm")}
        disabled={connect.isPending}
        onClick={() => {
          connect.mutate();
        }}
      >
        {label}
      </button>
    ) : undefined;

  function googleWay(): Way {
    const title = "Google mailbox";
    if (syncOff) return { title, tone: "idle", status: "Off here" };
    if (mailboxes.isPending) return { title, tone: "idle", status: "Checking" };
    if (mailboxes.isError)
      return {
        title,
        tone: "idle",
        status: "Not checked",
        detail: `couldn't load it: ${failureReason(mailboxes.error)}`,
        action: (
          <button type="button" className={buttonClass("secondary", "sm")} onClick={() => void mailboxes.refetch()}>
            Try again
          </button>
        ),
      };
    const mailbox =
      mailboxes.data.items.find((m) => m.provider === "google" && m.status === "connected") ??
      mailboxes.data.items.find((m) => m.provider === "google");
    if (mailbox === undefined) {
      const action = connectButton("Connect", "need");
      return {
        title,
        tone: action ? "need" : "idle",
        status: "Not connected",
        detail: "forwarding works meanwhile",
        action,
      };
    }
    if (mailbox.status !== "connected")
      return {
        title,
        tone: "bad",
        status: "Sync failed",
        detail: mailbox.last_error ?? "APRON can no longer read it",
        action: connectButton("Reconnect", "secondary"),
      };
    return {
      title: "Connected Google mailbox",
      tone: "ok",
      status: "Connected",
      detail: [
        mailbox.email_address,
        mailbox.folder_name ?? "no folder chosen yet",
        mailbox.last_synced_at === null ? "not synced yet" : `synced ${shortStamp(mailbox.last_synced_at, timezone)}`,
      ].join(" · "),
      action: admin ? (
        <Link to="/setup/mailboxes" className={buttonClass(mailbox.folder_name === null ? "need" : "secondary", "sm")}>
          Choose folder
        </Link>
      ) : undefined,
    };
  }

  function forwardWay(): Way {
    const title = "You forward it";
    if (stats.isPending) return { title, tone: "idle", status: "Counting" };
    const count = stats.data?.manual_forward_count_this_month;
    if (count === undefined) return { title, tone: "idle", status: "Ready", detail: "count not available" };
    if (count === 0) return { title, tone: "idle", status: "Ready", detail: "none this month" };
    return {
      title,
      tone: "ok",
      status: "In use",
      detail: `${count.toString()} ${count === 1 ? "email" : "emails"} this month`,
    };
  }

  const ways: Way[] = [
    googleWay(),
    {
      title: "IT allow-list",
      tone: "idle",
      status: "Not set up",
      detail: "your IT team lets APRON read a shared address",
      action: (
        <a
          href={IT_GUIDE_URL}
          target="_blank"
          rel="noreferrer"
          className="underline decoration-[#555] underline-offset-2 hover:decoration-fg"
        >
          Instructions
        </a>
      ),
    },
    forwardWay(),
    { title: "Shared mailbox", tone: "idle", status: "Not set up" },
  ];

  let forwarding: ReactNode;
  if (address.isPending) forwarding = <Skeleton className="h-3 w-56 max-w-full" />;
  else if (address.isError)
    forwarding = (
      <>
        <span data-testid="ingest-address" className="text-bad">
          could not be loaded.
        </span>
        <button type="button" className={buttonClass("secondary", "sm")} onClick={() => void address.refetch()}>
          Try again
        </button>
      </>
    );
  else if (address.data === null)
    forwarding = (
      <span data-testid="ingest-address" className="text-mut">
        none assigned to this workspace
      </span>
    );
  else
    forwarding = (
      <>
        <code data-testid="ingest-address" className="select-all font-mono text-[13px] text-fg">
          {address.data}
        </code>
        <CopyButton value={address.data} />
      </>
    );

  return (
    <div className="max-w-5xl text-xs">
      <h1 className="text-lg font-semibold">Supplier email</h1>
      <p className="mt-0.5 text-mut">
        How supplier mail reaches APRON. Forwarding always works; a connected mailbox saves you the forwarding.
      </p>

      <SetupColumns>
        {loading ? (
          <>
            <div className="rounded-[10px] border border-line px-3.5 py-3.5">
              <Skeleton className="h-2.5 w-2/3" />
            </div>
            <SkeletonRows label="Loading email setup" rows={4} columns={3} />
          </>
        ) : (
          <>
            <div className="flex flex-wrap items-center gap-x-2 gap-y-1 rounded-[10px] border border-line px-3.5 py-3">
              <span className="text-mut">Forward supplier mail to</span>
              {forwarding}
              <span className="ml-auto text-dim">always works, whatever else is set up</span>
            </div>

            {syncOff ? (
              <p className="mt-3 border-l-2 border-[#444] bg-sur px-2.5 py-2 text-mut">
                Mailbox sync is off in this deployment. Forwarding still works.
              </p>
            ) : connect.isError ? (
              <p role="alert" className="mt-3 text-bad">
                {isApiError(connect.error)
                  ? (connect.error.detail ?? connect.error.title)
                  : "The connect could not be started."}
              </p>
            ) : null}

            {/* Focusable so a keyboard can scroll the table sideways (axe scrollable-region-focusable). */}
            <div className="relative mt-4 overflow-x-auto" tabIndex={0} aria-label="Ways supplier mail arrives">
              <table className="w-full border-collapse">
                <thead>
                  <tr className="border-b border-line text-left text-[10.5px] text-dim">
                    <th className="py-1.5 pr-2.5 font-medium">Order</th>
                    <th className="py-1.5 pr-2.5 font-medium">How mail arrives</th>
                    <th className="py-1.5 pr-2.5 font-medium">Status</th>
                    <th className="py-1.5 pr-2.5 font-medium">Detail</th>
                    <th className="py-1.5 font-medium">
                      <span className="sr-only">Action</span>
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {ways.map((way, index) => (
                    <TierRow key={way.title} order={index + 1} {...way} />
                  ))}
                </tbody>
              </table>
            </div>
          </>
        )}
      </SetupColumns>
    </div>
  );
}
