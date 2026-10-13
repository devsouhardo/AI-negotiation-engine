import { queryOptions, useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import type { ReactElement, ReactNode } from "react";

import { apiClient } from "@/lib/apiClient";
import { authClient, isAdmin, useRole } from "@/lib/auth";
import { CHECKLIST_ROWS, checklistStatus } from "@/lib/checklist";
import { formatTenantDate } from "@/lib/tenantTime";

/** GET /settings, admin-read (issue 023): a buyer gets a 403. Shared so Setup and its index read one cache entry. */
export const settingsQuery = queryOptions({
  queryKey: ["settings"],
  queryFn: async () => {
    const { data } = await apiClient.GET("/settings", {});
    if (!data) throw new Error("No settings returned");
    return data;
  },
});

/** "Oct 12, 10:02" in the tenant's timezone: when settings were saved or a mailbox last synced. */
export function shortStamp(value: string, timezone: string | undefined): string {
  return formatTenantDate(value, timezone, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  });
}

// Exact path and hash, so /setup marks Workspace only while no section hash is set and never on /setup/email.
const ACTIVE = { exact: true, includeHash: true } as const;
const ITEM = "flex justify-between gap-3 rounded-md px-2.5 py-1.5 text-mut hover:text-fg";
const ON = { className: "bg-sur2 text-fg" } as const;

/**
 * The side index on /setup and /setup/email: Workspace, People and Onboarding are sections of /setup
 * (the router scrolls to the hash), Supplier email is its own page.
 */
export function SetupIndex(): ReactElement {
  const admin = isAdmin(useRole());
  const people = authClient.useActiveOrganization().data?.members.length;
  // Disabled for a buyer, whose GET /settings is a 403.
  const settings = useQuery({ ...settingsQuery, enabled: admin });
  const done = settings.data
    ? checklistStatus(settings.data.checklist).filter((row) => row.status === "done").length
    : undefined;

  const count = (value: string | undefined): ReactElement | null =>
    value === undefined ? null : <span className="font-mono text-[10.5px] text-dim">{value}</span>;

  return (
    <nav
      aria-label="Setup sections"
      className="flex flex-wrap gap-0.5 text-xs md:sticky md:top-4 md:flex-col md:self-start"
    >
      <Link to="/setup" activeOptions={ACTIVE} activeProps={ON} className={ITEM}>
        Workspace
      </Link>
      <Link to="/setup" hash="people" activeOptions={ACTIVE} activeProps={ON} className={ITEM}>
        People{count(people?.toString())}
      </Link>
      <Link to="/setup" hash="onboarding" activeOptions={ACTIVE} activeProps={ON} className={ITEM}>
        Onboarding{count(done === undefined ? undefined : `${done.toString()} of ${CHECKLIST_ROWS.length.toString()}`)}
      </Link>
      <Link to="/setup/email" activeOptions={ACTIVE} activeProps={ON} className={ITEM}>
        Supplier email
      </Link>
    </nav>
  );
}

/** Setup's two-column body: the index beside the page's content, stacked on a phone. */
export function SetupColumns({ children }: { children: ReactNode }): ReactElement {
  return (
    <div className="mt-4 grid gap-4 md:grid-cols-[170px_minmax(0,1fr)] md:gap-[26px]">
      <SetupIndex />
      <div className="min-w-0">{children}</div>
    </div>
  );
}
