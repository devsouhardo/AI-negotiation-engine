import { queryOptions, useQuery } from "@tanstack/react-query";
import { createFileRoute, Link } from "@tanstack/react-router";
import { useEffect, useSyncExternalStore } from "react";
import type { ReactElement } from "react";

import { isApiError } from "@/api/client";
import { AlsoNeedsYou, NeedsYou } from "@/components/overview/AlsoNeedsYou";
import { DealsInMotion } from "@/components/overview/DealsInMotion";
import { waitsOnYou, type Deal } from "@/components/overview/deals";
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

  if (session.data === null) return <Index />;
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

// What APRON keeps to with a connected mailbox, as the Google OAuth review reads it.
const PROMISES = [
  { title: "Read only mailbox", line: "APRON reads one folder you choose. It never sends mail from it." },
  { title: "Your records only", line: "What it reads becomes your own procurement records, nothing else." },
  { title: "People decide", line: "Every high-impact action waits for a named person." },
] as const;

// This route remains public so Google's OAuth consent screen can open it: it says what APRON is
// and links the privacy policy.
export function Index(): ReactElement {
  return (
    <main className="mx-auto max-w-[652px] px-4 py-16 text-[13px] leading-relaxed">
      <p className="mb-[26px] font-mono text-xs font-bold tracking-[0.12em]">APRON</p>
      <h1 className="mb-2.5 text-2xl font-semibold tracking-[-0.01em]">
        Procurement negotiation, with a person approving every big step
      </h1>
      <p className="mb-[18px] text-mut">
        APRON is a procurement negotiation service operated by Ledgercross. It reads supplier quotes
        from the documents a buyer uploads and from the mailbox folder a buyer connects, turns them into
        checked prices, compares them under the buyer&apos;s own rules, and routes every high-impact
        action to a named approver.
      </p>
      <ul className="mb-[22px] grid gap-px overflow-hidden rounded-[10px] border border-line bg-line sm:grid-cols-3">
        {PROMISES.map((promise) => (
          <li key={promise.title} className="bg-bg px-3.5 py-3">
            <p className="font-semibold">{promise.title}</p>
            <p className="text-xs text-mut">{promise.line}</p>
          </li>
        ))}
      </ul>
      <nav aria-label="Get started" className="flex gap-2.5">
        <Link className={buttonClass("primary")} to="/sign-in">
          Sign in
        </Link>
        <Link className={buttonClass("secondary")} to="/privacy">
          Privacy policy
        </Link>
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
  <Link to="/documents/upload" className={buttonClass("primary")}>
    Add documents
  </Link>
);

// Tailwind's md: below it the phone bar shows and Home follows the phone mock (#786).
const WIDE = "(min-width: 48rem)";

function subscribeWide(onChange: () => void): () => void {
  const query = window.matchMedia(WIDE);
  query.addEventListener("change", onChange);
  return () => {
    query.removeEventListener("change", onChange);
  };
}

/** True at md and wider, following the window as it resizes. */
function useWide(): boolean {
  return useSyncExternalStore(subscribeWide, () => window.matchMedia(WIDE).matches);
}

/**
 * Home: the four savings stages, every deal on its journey, and what else waits on you.
 * A phone reads one merged Needs you list first, then files working, the other deals and the stages.
 */
export function OverviewPage({
  tenantName,
}: {
  tenantName?: string;
} = {}): ReactElement {
  const timezone = useTenantTimezone();
  const wide = useWide();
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
  const otherReviews = reviews.data?.filter((review) => !inDeals.has(review.id));
  const otherApprovals = approvals.data?.filter((approval) => !inDeals.has(approval.id));
  const needsYouFailed = reviews.isError || approvals.isError;
  // A phone lists the deals waiting on you under Needs you, so its Deals in motion keeps the rest.
  const motion = (deals.data ?? []).filter((deal) => wide || !waitsOnYou(deal));

  const kpis = (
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
  );

  // Left out on a phone when every deal already sits under Needs you.
  const dealsInMotion =
    wide || motion.length > 0 || deals.data === undefined || deals.data.length === 0 ? (
      <DealsInMotion deals={motion}>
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
    ) : null;

  const needsYouHeading = wide ? "Also needs you" : "Needs you";
  const needsYou = (
    <div>
      {deals.data && otherReviews && otherApprovals ? (
        wide ? (
          <AlsoNeedsYou reviews={otherReviews} approvals={otherApprovals} />
        ) : (
          <NeedsYou deals={deals.data} reviews={otherReviews} approvals={otherApprovals} />
        )
      ) : (
        <section aria-label={needsYouHeading}>
          <h2 className="text-sm font-semibold">{needsYouHeading}</h2>
          {needsYouFailed || deals.isError ? null : (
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
  );

  const files = (
    <div>
      {working.isPending ? (
        <SkeletonRows rows={2} columns={2} label="Loading files" />
      ) : (
        <FilesWorking documents={working.data ?? []} total={counts.data?.working ?? working.data?.length ?? 0} />
      )}
      {working.isError ? (
        <ErrorState
          message={errorTitle(working.error, "Files could not be loaded.")}
          onRetry={() => void working.refetch()}
          stale={working.data !== undefined}
        />
      ) : null}
    </div>
  );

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

      {firstDay ? (
        <>
          {kpis}
          <FirstDay />
        </>
      ) : wide ? (
        <>
          {kpis}
          {dealsInMotion}
          <div className="grid gap-7 lg:grid-cols-2">
            {needsYou}
            {files}
          </div>
        </>
      ) : (
        <>
          {needsYou}
          {files}
          {dealsInMotion}
          {kpis}
        </>
      )}
    </div>
  );
}
