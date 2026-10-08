import type { ReactElement } from "react";

import type { components } from "@/api/types";
import { subjectHref } from "@/lib/subjectLink";
import { formatTenantDateTime, useTenantTimezone } from "@/lib/tenantTime";

type Run = components["schemas"]["RunOut"];

export function RecentActivity({
  runs,
  loading = false,
  error,
}: {
  runs: readonly Run[];
  loading?: boolean;
  error?: string;
}): ReactElement {
  const timezone = useTenantTimezone();
  return (
    <section aria-labelledby="recent-activity-heading">
      <h2 id="recent-activity-heading" className="mb-2 text-sm font-medium">
        Recent AI activity
      </h2>
      {loading ? <p className="text-xs text-mut">Loading recent activity</p> : null}
      {error ? (
        <p role="alert" className="text-xs text-bad">
          {error}
        </p>
      ) : null}
      {!loading && error === undefined && runs.length === 0 ? (
        <p className="text-xs text-mut">No recent AI activity.</p>
      ) : null}
      {runs.length > 0 ? (
        <ul className="divide-y divide-line/60 border-y border-line">
          {runs.map((run) => {
            const blocked = run.status === "blocked";
            return (
              <li key={run.id}>
                <a
                  href={subjectHref(run, "/activity")}
                  data-testid={`activity-run-${run.id}`}
                  className="grid grid-cols-[minmax(0,1fr)] gap-x-3 gap-y-0.5 py-2 text-xs hover:bg-sur sm:grid-cols-[9rem_8rem_minmax(0,1fr)]"
                >
                  <span className="whitespace-nowrap text-mut">
                    {formatTenantDateTime(run.created_at, timezone)}
                  </span>
                  <span className={`break-all ${blocked ? "text-bad" : "text-mut"}`}>
                    {run.kind}
                  </span>
                  <span className="break-words">
                    {run.reason ?? (run.status === "ok" ? "completed" : run.status)}
                  </span>
                </a>
              </li>
            );
          })}
        </ul>
      ) : null}
    </section>
  );
}

