import { useEffect } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { createFileRoute, Link } from "@tanstack/react-router";
import type { ReactElement } from "react";

import { isApiError } from "@/api/client";
import { CopyField } from "@/components/email/CopyField";
import { TierRow, type TierRowStatus } from "@/components/email/TierRow";
import { apiClient } from "@/lib/apiClient";
import { isAdmin, useRole } from "@/lib/auth";

import { STATE_KEY } from "./integrations.mailbox.callback";

export const Route = createFileRoute("/setup_/email")({
  component: SetupEmail,
});

// docs/integrations/it-guide.md; a build from another repository or with a public copy of the
// guide sets VITE_IT_GUIDE_URL (docs/runbooks/handover.md). Blank means unset.
const IT_GUIDE_URL =
  import.meta.env.VITE_IT_GUIDE_URL ||
  "https://github.com/ledgercross-team/APRON/blob/main/docs/integrations/it-guide.md";

export function SetupEmail(): ReactElement {
  useEffect(() => {
    document.title = "Email setup · APRON";
  }, []);

  const role = useRole();
  const admin = isAdmin(role);

  // Any member may read the address; /settings is admin-only.
  const address = useQuery({
    queryKey: ["ingest-address"],
    queryFn: async () => {
      const { data } = await apiClient.GET("/ingest/address");
      return data ?? null;
    },
    retry: false,
  });

  const mailboxes = useQuery({
    queryKey: ["mailboxes"],
    queryFn: async () => {
      const { data } = await apiClient.GET("/mailboxes");
      return data ?? [];
    },
    retry: false,
  });

  const stats = useQuery({
    queryKey: ["ingest-stats"],
    queryFn: async () => {
      const { data } = await apiClient.GET("/ingest/stats");
      return data ?? null;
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
      globalThis.sessionStorage.setItem(STATE_KEY, data.state);
      globalThis.location.href = data.auth_url;
    },
  });

  if (address.isPending && mailboxes.isPending && stats.isPending) {
    return <div className="p-4 text-xs text-mut">Loading</div>;
  }

  const ingestAddress = address.data?.ingest_address ?? null;

  // Primary row state derivation
  let primaryStatus: TierRowStatus = "pending";
  let primaryDetail = "Gmail: pending, not connected yet";
  let primaryLastSynced: string | null = null;
  let primaryError: string | null = null;
  let primaryAction: ReactElement | undefined = undefined;

  if (mailboxes.isError) {
    if (
      isApiError(mailboxes.error) &&
      mailboxes.error.type === "feature_disabled"
    ) {
      primaryStatus = "pending";
      primaryDetail = "Gmail: pending, not connected yet";
    } else {
      primaryStatus = "error";
      primaryDetail =
        mailboxes.error instanceof Error
          ? mailboxes.error.message
          : "Mailbox sync error";
      primaryError =
        mailboxes.error instanceof Error ? mailboxes.error.message : null;
    }
  } else if (mailboxes.data !== undefined) {
    const googleMailbox =
      mailboxes.data.find((m) => m.provider === "google") ?? mailboxes.data[0];

    if (!googleMailbox) {
      primaryStatus = "pending";
      primaryDetail = "Gmail: pending, not connected yet";
      if (admin) {
        primaryAction = (
          <button
            type="button"
            className="border border-fg px-2 py-0.5 text-xs hover:bg-fg hover:text-bg cursor-pointer disabled:opacity-50"
            disabled={connect.isPending}
            onClick={() => {
              connect.mutate();
            }}
          >
            Connect
          </button>
        );
      }
    } else if (googleMailbox.status === "connected") {
      primaryStatus = "connected";
      primaryDetail = `connected: ${googleMailbox.email_address}${
        googleMailbox.folder_name ? ` (${googleMailbox.folder_name})` : ""
      }`;
      primaryLastSynced = googleMailbox.last_synced_at;
      if (admin) {
        primaryAction = (
          <Link
            to="/setup/mailboxes"
            className="underline text-xs hover:text-fg text-mut"
          >
            Choose folder
          </Link>
        );
      }
    } else if (googleMailbox.status === "error") {
      primaryStatus = "error";
      primaryDetail = googleMailbox.last_error ?? "Sync error";
      primaryError = googleMailbox.last_error;
      if (admin) {
        primaryAction = (
          <button
            type="button"
            className="border border-fg px-2 py-0.5 text-xs hover:bg-fg hover:text-bg cursor-pointer disabled:opacity-50"
            disabled={connect.isPending}
            onClick={() => {
              connect.mutate();
            }}
          >
            Reconnect
          </button>
        );
      }
    } else {
      primaryStatus = "pending";
      primaryDetail = "Gmail: pending, not connected yet";
      if (admin) {
        primaryAction = (
          <button
            type="button"
            className="border border-fg px-2 py-0.5 text-xs hover:bg-fg hover:text-bg cursor-pointer disabled:opacity-50"
            disabled={connect.isPending}
            onClick={() => {
              connect.mutate();
            }}
          >
            Connect
          </button>
        );
      }
    }
  }

  // Fallback 2 (Manual forward) state derivation
  let fallback2Status: TierRowStatus = "not_configured";
  let fallback2Detail = "not used this month";

  if (stats.isPending) {
    fallback2Detail = "Loading...";
  } else if (stats.isError) {
    fallback2Detail = "count not available";
  } else if (stats.data) {
    const count = stats.data.manual_forward_count_this_month;
    fallback2Status = count > 0 ? "connected" : "not_configured";
    fallback2Detail =
      count > 0
        ? `used ${count.toString()} times this month`
        : "not used this month";
  }

  return (
    <div className="p-4 text-sm max-w-4xl">
      <h1 className="text-base font-semibold">Email ingestion</h1>
      <p className="mt-1 text-xs text-mut">
        Forwarding address, mailbox connectors, and ingestion status across four
        tiers.
      </p>

      <div className="mt-6 border border-line p-3">
        {ingestAddress !== null ? (
          <CopyField
            label="Forwarding address"
            value={ingestAddress}
            testId="ingest-address"
          />
        ) : (
          <p className="text-xs text-mut" data-testid="ingest-address">
            Forwarding address:{" "}
            {address.isPending
              ? "loading"
              : address.isError
                ? "could not be loaded"
                : "none assigned to this organization"}
          </p>
        )}
      </div>
      {connect.isError && (
        <p className="mt-2 text-xs text-mut" role="alert">
          {isApiError(connect.error) &&
          connect.error.type === "feature_disabled"
            ? "Mailbox sync is off in this environment."
            : isApiError(connect.error)
              ? (connect.error.detail ?? connect.error.title)
              : "The connect could not be started."}
        </p>
      )}

      {/* Focusable so a keyboard can scroll the table sideways (axe scrollable-region-focusable). */}
      <div
        className="mt-6 overflow-x-auto"
        tabIndex={0}
        aria-label="Ingestion tiers"
      >
        <table className="w-full border-collapse text-xs">
          <thead>
            <tr className="border-b border-mut/40 text-left">
              <th className="py-2 pr-4 font-normal text-mut">Tier</th>
              <th className="py-2 pr-4 font-normal text-mut">Source</th>
              <th className="py-2 pr-4 font-normal text-mut">Status</th>
              <th className="py-2 pr-4 font-normal text-mut">Detail</th>
              <th className="py-2 font-normal text-mut" />
            </tr>
          </thead>
          <tbody>
            <TierRow
              label="Primary"
              title="Google mailbox connector"
              status={primaryStatus}
              detail={primaryDetail}
              lastSyncedAt={primaryLastSynced}
              error={primaryError}
              action={primaryAction}
            />
            <TierRow
              label="Fallback 1"
              title="IT allow-list"
              status="not_configured"
              detail="not configured"
              action={
                <a
                  href={IT_GUIDE_URL}
                  target="_blank"
                  rel="noreferrer"
                  className="underline text-xs text-mut hover:text-fg"
                >
                  IT allow-list instructions
                </a>
              }
            />
            <TierRow
              label="Fallback 2"
              title="Manual forward"
              status={fallback2Status}
              detail={fallback2Detail}
            />
            <TierRow
              label="Fallback 3"
              title="Shared mailbox"
              status="not_configured"
              detail="not configured"
            />
          </tbody>
        </table>
      </div>

      <p className="mt-8 text-xs text-mut">
        Need help setting up automated mail flow? See the{" "}
        <a
          href={IT_GUIDE_URL}
          target="_blank"
          rel="noreferrer"
          className="underline text-fg"
        >
          IT allow-list instructions
        </a>
        .
      </p>
    </div>
  );
}
