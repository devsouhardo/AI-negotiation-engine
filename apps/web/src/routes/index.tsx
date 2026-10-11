import { queryOptions, useQuery } from "@tanstack/react-query";
import { createFileRoute } from "@tanstack/react-router";
import { useEffect } from "react";
import type { ReactElement } from "react";

import { isApiError } from "@/api/client";
import { AlsoNeedsYou } from "@/components/overview/AlsoNeedsYou";
import { DealsInMotion } from "@/components/overview/DealsInMotion";
import type { Deal } from "@/components/overview/deals";
import { FilesWorking } from "@/components/overview/FilesWorking";
import { FirstDay } from "@/components/overview/FirstDay";
import { Kpis, KpisSkeleton } from "@/components/overview/Kpis";
import { buttonClass } from "@/components/ui/button";
import { EmptyState, ErrorState, SkeletonRows } from "@/components/ui/states";
import { authClient } from "@/lib/auth";
import { readBoot } from "@/lib/bootCache";
import { apiClient } from "@/lib/apiClient";
import {
  documentCountsQuery,
  openReviewQuery,
  pendingApprovalsQuery,
  savingsSummaryQuery,
} from "@/lib/journeyQueries";
import { formatTenantDay, tenantWeekStart, useTenantTimezone } from "@/lib/tenantTime";

export const Route = createFileRoute("/")({
  component: IndexRoute,
});

// Keep the registered OAuth homepage readable when signed out. Signed-in
// visitors enter the dashboard at the same URL.
function IndexRoute(): ReactElement {
  const session = authClient.useSession();

  // A reload of a signed-in tab renders the overview while the session revalidates (#770).
  const booting = session.isPending && readBoot() !== null;
  if (session.data === null && !booting) return <Index />;
  return <SignedInOverview />;
}

// A signed-out visitor must never trigger useActiveOrganization()'s request:
// it 401s with no session, and this route stays public for Google's OAuth
// consent screen. Splitting it into its own component (mounted only once
// IndexRoute confirms a session) keeps that call out of the anonymous path.
function SignedInOverview(): ReactElement {
  const organization = authClient.useActiveOrganization();
  const tenantName = organization.data?.name ?? readBoot()?.orgName;
  return <OverviewPage {...(tenantName === undefined ? {} : { tenantName })} />;
}

// This route remains public so Google's OAuth consent screen can open it.
export function Index(): ReactElement {
  return (
    <main className="mx-auto max-w-2xl p-4 text-sm leading-relaxed">
      <h1 className="text-base font-semibold">APRON</h1>
      <p className="mt-2 text-mut">
        APRON is a procurement negotiation service operated by Ledgercross. It
        collects supplier quotes from the documents a buyer uploads and from the
        mailbox folder a buyer connects, extracts structured pricing facts,
        compares them under the buyer&apos;s own rules, and routes every
        high-impact action to a named human approver.
      </p>
      <p className="mt-2 text-mut">
        A connected mailbox is read only. APRON reads the folder the buyer
        chooses, never sends mail from it, and uses what it reads only to
        produce that buyer&apos;s own procurement records.
      </p>
      <nav className="mt-5 flex gap-4 text-xs">
        <a className="underline" href="/privacy">
          Privacy policy
        </a>
        <a className="underline" href="/sign-in">
          Sign in
        </a>
      </nav>
    </main>
  );
}

function errorTitle(error: unknown, fallback: string): string {
  if (isApiError(error)) return error.title;
  if (error instanceof Error && error.message.trim() !== "") {
    return error.message;
  }
  return fallback;
}

function weekLabel(timezone: string | undefined): string {
  return formatTenantDay(tenantWeekStart(new Date(), timezone), timezone);
}

// Home's deals (#774): the API orders them most urgent first and caps the list.
export const dealsQuery = queryOptions({
  queryKey: ["home", "deals"],
  queryFn: async (): Promise<Deal[]> => {
    const { data } = await apiClient.GET("/home/deals");
    if (data === undefined) throw new Error("The API returned no deals");
    return data;
  },
  refetchInterval: 30_000,
  refetchOnWindowFocus: true,
});

const FILES_WORKING_LIMIT = 4;

// Documents in flight, polled faster while any are moving, like the documents screen.
const workingDocumentsQuery = queryOptions({
  queryKey: ["documents", "working", "home"],
  queryFn: async () => {
    const { data } = await apiClient.GET("/documents", {
      params: { query: { group: ["working"], limit: FILES_WORKING_LIMIT, offset: 0 } },
    });
    if (data === undefined) throw new Error("The API returned no documents");
    return data.items;
  },
  refetchOnWindowFocus: true,
  refetchInterval: (query) => ((query.state.data?.length ?? 0) > 0 ? 5_000 : 30_000),
});

const ADD_DOCUMENTS = (
  <a href="/documents/upload" className={buttonClass("primary")}>
    Add documents
  </a>
);

/** Home: the four savings stages, every deal on its journey, and what else waits on you. */
export function OverviewPage({
  tenantName,
}: {
  tenantName?: string;
} = {}): ReactElement {
  const timezone = useTenantTimezone();
  const summary = useQuery(savingsSummaryQuery);
  const deals = useQuery(dealsQuery);
  const approvals = useQuery(pendingApprovalsQuery);
  const reviews = useQuery(openReviewQuery);
  const counts = useQuery(documentCountsQuery);
  const working = useQuery(workingDocumentsQuery);

  useEffect(() => {
    document.title = tenantName ? `Home · ${tenantName} · APRON` : "Home · APRON";
  }, [tenantName]);

  // A tenant with no deals and no documents yet sees the path, not empty lists.
  const firstDay = deals.data?.length === 0 && counts.data?.total === 0;
  // Review items and approvals a deal already shows are not repeated below it.
  const inDeals = new Set((deals.data ?? []).flatMap((deal) => [deal.review_item_id, deal.approval_id]));
  const needsYouFailed = reviews.isError || approvals.isError;

  return (
    <div className="grid max-w-[1500px] gap-7">
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-lg font-semibold">Home</h1>
          <p className="mt-0.5 text-xs text-mut">
            Week of {weekLabel(timezone)}
            {summary.data ? ` · ${summary.data.currency}` : ""}
          </p>
        </div>
        {ADD_DOCUMENTS}
      </header>

      <section aria-labelledby="overview-kpis-heading">
        <h2 id="overview-kpis-heading" className="sr-only">
          Savings KPIs
        </h2>
        {summary.isPending ? <KpisSkeleton /> : null}
        {summary.data ? <Kpis summary={summary.data} /> : null}
        {summary.isError ? (
          <ErrorState
            message={errorTitle(summary.error, "The savings summary could not be loaded.")}
            onRetry={() => void summary.refetch()}
            stale={summary.data !== undefined}
          />
        ) : null}
      </section>

      {firstDay ? (
        <FirstDay />
      ) : (
        <>
          <DealsInMotion deals={deals.data ?? []}>
            {deals.isPending ? <SkeletonRows rows={4} columns={4} label="Loading deals" /> : null}
            {deals.isError ? (
              <ErrorState
                message={errorTitle(deals.error, "Deals could not be loaded.")}
                onRetry={() => void deals.refetch()}
                stale={deals.data !== undefined}
              />
            ) : null}
            {deals.data?.length === 0 ? (
              <EmptyState
                title="Nothing in motion yet"
                reason="A deal appears here once APRON finds a saving, a question it will not guess, or a negotiation in your documents."
                actions={ADD_DOCUMENTS}
              />
            ) : null}
          </DealsInMotion>

          <div className="grid gap-7 lg:grid-cols-2">
            <div>
              {deals.data && reviews.data && approvals.data ? (
                <AlsoNeedsYou
                  reviews={reviews.data.filter((review) => !inDeals.has(review.id))}
                  approvals={approvals.data.filter((approval) => !inDeals.has(approval.id))}
                />
              ) : (
                <section aria-labelledby="also-needs-you-heading">
                  <h2 id="also-needs-you-heading" className="text-sm font-semibold">
                    Also needs you
                  </h2>
                  {needsYouFailed ? null : (
                    <SkeletonRows rows={2} columns={3} label="Loading what needs you" />
                  )}
                </section>
              )}
              {needsYouFailed ? (
                <ErrorState
                  message={errorTitle(reviews.error ?? approvals.error, "What needs you could not be loaded.")}
                  onRetry={() => {
                    void reviews.refetch();
                    void approvals.refetch();
                  }}
                  stale={reviews.data !== undefined && approvals.data !== undefined}
                />
              ) : null}
            </div>
            <div>
              {working.isPending ? (
                <SkeletonRows rows={2} columns={2} label="Loading files" />
              ) : (
                <FilesWorking
                  documents={working.data ?? []}
                  total={counts.data?.working ?? working.data?.length ?? 0}
                />
              )}
              {working.isError ? (
                <ErrorState
                  message={errorTitle(working.error, "Files could not be loaded.")}
                  onRetry={() => void working.refetch()}
                  stale={working.data !== undefined}
                />
              ) : null}
            </div>
          </div>
        </>
      )}
    </div>
  );
}
