import {
  dehydrate,
  hydrate,
  onlineManager,
  type DehydratedState,
  type QueryClient,
} from "@tanstack/react-query";

import { resetSessionToken } from "./apiClient";
import { authClient } from "./auth";

/**
 * What this tab last rendered, so a reload paints the app shell and the last data at
 * once while auth and the API answer in the background (#770). Lives in sessionStorage:
 * one tab, gone when the tab closes, and dropped on every session change (sign-in,
 * sign-out, organization switch, a 401) before another tenant's data could show.
 */
export type Boot = { orgId: string; orgName: string };

const BOOT_KEY = "apron:boot";
const QUERIES_KEY = "apron:queries";
const SAVE_DELAY_MS = 1000;

type SavedQueries = { orgId: string; state: DehydratedState };

function storage(): Storage | null {
  try {
    return window.sessionStorage;
  } catch {
    return null;
  }
}

export function readBoot(): Boot | null {
  const raw = storage()?.getItem(BOOT_KEY);
  if (!raw) return null;
  try {
    const value = JSON.parse(raw) as Partial<Boot>;
    return typeof value.orgId === "string" && typeof value.orgName === "string"
      ? { orgId: value.orgId, orgName: value.orgName }
      : null;
  } catch {
    return null;
  }
}

export function writeBoot(boot: Boot): void {
  const store = storage();
  if (!store) return;
  if (readBoot()?.orgId !== boot.orgId) store.removeItem(QUERIES_KEY);
  store.setItem(BOOT_KEY, JSON.stringify(boot));
}

export function clearBoot(): void {
  const store = storage();
  store?.removeItem(BOOT_KEY);
  store?.removeItem(QUERIES_KEY);
}

/**
 * Restores the boot tenant's saved queries marked stale (so every screen refetches on
 * mount while showing them), then saves the cache at most once a second for as long as
 * a boot record exists. Returns the unsubscribe.
 */
export function persistQueries(client: QueryClient): () => void {
  const store = storage();
  if (!store) return () => undefined;

  const boot = readBoot();
  const raw = boot === null ? null : store.getItem(QUERIES_KEY);
  if (boot !== null && raw) {
    try {
      const saved = JSON.parse(raw) as SavedQueries;
      if (saved.orgId === boot.orgId) {
        hydrate(client, saved.state);
        void client.invalidateQueries({ refetchType: "none" });
      }
    } catch {
      store.removeItem(QUERIES_KEY);
    }
  }

  let timer: ReturnType<typeof setTimeout> | null = null;
  const unsubscribe = client.getQueryCache().subscribe(() => {
    if (timer !== null) return;
    timer = setTimeout(() => {
      timer = null;
      const current = readBoot();
      if (current === null) return;
      try {
        const saved: SavedQueries = { orgId: current.orgId, state: dehydrate(client) };
        store.setItem(QUERIES_KEY, JSON.stringify(saved));
      } catch {
        // Over the storage quota: the next reload simply starts from skeletons.
      }
    }, SAVE_DELAY_MS);
  });
  return () => {
    unsubscribe();
    if (timer !== null) clearTimeout(timer);
  };
}

let holding = false;

/**
 * Holds every query and mutation while a booted tab waits to learn whether its user still
 * belongs to the boot tenant: cached data renders, but no tenant request leaves before
 * membership is confirmed (a removed member must not fire a burst of 403s).
 */
export function holdUntilTenantConfirmed(): void {
  holding = true;
  onlineManager.setOnline(false);
}

/**
 * Ends the hold. `stale` means the held work belongs to no one now (signed out, no longer a
 * member, or another organization is active): cancel it and forget the cache first.
 */
export async function releaseTenantHold(client: QueryClient, stale: boolean): Promise<void> {
  if (!holding) return;
  holding = false;
  if (stale) {
    clearBoot();
    await client.cancelQueries();
    client.clear();
  }
  onlineManager.setOnline(navigator.onLine);
}

/**
 * The only way the app changes the active organization (organization menu, a new organization,
 * an accepted invitation). From the moment it is active every token is minted for it, so every
 * query is held and the previous tenant's cache dropped before anything can render or refetch;
 * the gate releases the hold once it knows the new tenant. Returns Better Auth's error, if any;
 * nothing is held then.
 */
export async function switchOrganization(client: QueryClient, organizationId: string) {
  const { error } = await authClient.organization.setActive({ organizationId });
  if (error) return error;
  resetSessionToken();
  holdUntilTenantConfirmed();
  clearBoot();
  await client.cancelQueries();
  client.clear();
  return null;
}
