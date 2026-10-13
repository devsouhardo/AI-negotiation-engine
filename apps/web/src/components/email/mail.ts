import { useMutation, useQuery } from "@tanstack/react-query";

import { isApiError } from "@/api/client";
import { ingestAddressQuery } from "@/components/documents/DocumentsTable";
import { apiClient } from "@/lib/apiClient";
import { STATE_KEY } from "@/routes/integrations.mailbox.callback";

// Shared by Supplier email (/setup/email) and Mailboxes (/setup/mailboxes).

export const MAILBOXES_KEY = ["mailboxes"] as const;

/** Connect (and, on older builds, the list) answers this when mailbox sync is off in this deployment. */
export function isSyncOff(error: unknown): boolean {
  return isApiError(error) && error.type === "feature_disabled";
}

/** The workspace's forwarding address; any member may read it (/settings is admin-only). */
export function useIngestAddress() {
  // The documents screens cache the whole response under this key; select the address from it.
  return useQuery({ ...ingestAddressQuery, select: (data) => data?.ingest_address ?? null });
}

/** The tenant's mailbox connections, newest first, and whether this deployment syncs mailboxes at all.
 *  A disconnected one is history, not a mailbox, so it is left out. */
export function useMailboxes() {
  return useQuery({
    queryKey: MAILBOXES_KEY,
    queryFn: async () => {
      const { data } = await apiClient.GET("/mailboxes");
      return data ?? { sync_enabled: true, items: [] };
    },
    select: (list) => ({ ...list, items: list.items.filter((mailbox) => mailbox.status !== "revoked") }),
    retry: false,
  });
}

/** Starts Google's consent flow; the same call reconnects a broken mailbox. */
export function useConnectMailbox() {
  return useMutation({
    mutationFn: async () => {
      const { data } = await apiClient.POST("/mailboxes/connect", { body: { provider: "google" } });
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
}
