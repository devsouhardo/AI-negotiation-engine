import { useQuery } from "@tanstack/react-query";
import { createFileRoute } from "@tanstack/react-router";
import { useEffect } from "react";
import type { ReactElement } from "react";

import { isApiError } from "@/api/client";
import type { components } from "@/api/types";
import { authClient } from "@/lib/auth";
import type { MemberLike } from "@/lib/memberName";
import { apiClient } from "@/lib/apiClient";
import { formatTenantDate, useTenantTimezone } from "@/lib/tenantTime";
import { Kpis } from "@/components/overview/Kpis";
import { NeedsYou } from "@/components/overview/NeedsYou";
import { RecentActivity } from "@/components/overview/RecentActivity";
import { TopOpportunities } from "@/components/overview/TopOpportunities";

type SavingsSummary = components["schemas"]["SavingsSummary"];
type Opportunity = components["schemas"]["OpportunityOut"];
type Approval = components["schemas"]["ApprovalOut"];
type Negotiation = components["schemas"]["NegotiationOut"];
type ReviewItem = components["schemas"]["ReviewItemOut"];
type Run = components["schemas"]["RunOut"];
type Policy = components["schemas"]["NegotiationPolicyRead"];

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
  return (
    <OverviewPage
      {...(organization.data?.name === undefined
        ? {}
        : { tenantName: organization.data.name })}
      members={organization.data?.members ?? []}
    />
  );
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
  return formatTenantDate(new Date().toISOString(), timezone, {
    day: "numeric",
    month: "short",
    year: "numeric",
  });
}

export function OverviewPage({
  tenantName,
  members = [],
}: {
  tenantName?: string;
  members?: readonly MemberLike[];
} = {}): ReactElement {
  const timezone = useTenantTimezone();
  const summaryQuery = useQuery({
    queryKey: ["savings-summary"],
    queryFn: async (): Promise<SavingsSummary> => {
      const { data } = await apiClient.GET("/savings/summary");
      if (data === undefined) throw new Error("The API returned no savings summary");
      return data;
    },
    staleTime: 0,
    refetchOnWindowFocus: true,
    refetchInterval: false,
  });

  const opportunitiesQuery = useQuery({
    queryKey: ["opportunities", "overview"],
    queryFn: async (): Promise<Opportunity[]> => {
      const { data } = await apiClient.GET("/opportunities", {
        params: { query: { status: "open", limit: 5, offset: 0 } },
      });
      return data?.items ?? [];
    },
    staleTime: 0,
    refetchOnWindowFocus: true,
    refetchInterval: false,
  });

  const approvalsQuery = useQuery({
    queryKey: ["approvals", "pending"],
    queryFn: async (): Promise<Approval[]> => {
      const { data } = await apiClient.GET("/approvals", {
        params: { query: { status: "pending" } },
      });
      return data ?? [];
    },
    staleTime: 0,
    refetchOnWindowFocus: true,
    refetchInterval: false,
  });

  const negotiationsQuery = useQuery({
    queryKey: ["negotiations"],
    queryFn: async (): Promise<Negotiation[]> => {
      const { data } = await apiClient.GET("/negotiations");
      return data?.items ?? [];
    },
    staleTime: 0,
    refetchOnWindowFocus: true,
    refetchInterval: false,
  });

  const reviewQuery = useQuery({
    queryKey: ["review", "open"],
    queryFn: async (): Promise<ReviewItem[]> => {
      const { data } = await apiClient.GET("/review", {
        params: { query: { status: "open" } },
      });
      return data ?? [];
    },
    staleTime: 0,
    refetchOnWindowFocus: true,
    refetchInterval: false,
  });

  const activityQuery = useQuery({
    queryKey: ["activity-runs", "overview"],
    queryFn: async (): Promise<Run[]> => {
      const { data } = await apiClient.GET("/activity/runs", {
        params: { query: { limit: 4, offset: 0 } },
      });
      if (data === undefined) throw new Error("The API returned no activity runs");
      return data.items;
    },
    staleTime: 0,
    refetchOnWindowFocus: true,
    refetchInterval: false,
  });

  const policyQuery = useQuery({
    queryKey: ["policy"],
    queryFn: async (): Promise<Policy> => {
      const { data } = await apiClient.GET("/policy");
      if (data === undefined) throw new Error("The API returned no policy");
      return data;
    },
    staleTime: 0,
    refetchOnWindowFocus: true,
    refetchInterval: false,
  });

  useEffect(() => {
    document.title = "Overview · APRON";
  }, []);

  const counters =
    negotiationsQuery.data?.filter((negotiation) => negotiation.state === "COUNTER") ??
    [];
  const needsYouErrors = [
    ...(approvalsQuery.isError
      ? [errorTitle(approvalsQuery.error, "Pending approvals could not be loaded")]
      : []),
    ...(negotiationsQuery.isError
      ? [errorTitle(negotiationsQuery.error, "Waiting counters could not be loaded")]
      : []),
    ...(reviewQuery.isError
      ? [errorTitle(reviewQuery.error, "Open review items could not be loaded")]
      : []),
  ];

  return (
    <div className="grid max-w-[1500px] gap-7">
      <header>
        <h1 className="text-lg font-semibold">{tenantName ?? "Overview"}</h1>
        <p className="mt-1 text-xs text-mut">
          Week of {weekLabel(timezone)} · {summaryQuery.data?.currency ?? "Currency unavailable"} ·
          {" "}
          {policyQuery.data
            ? `autonomy level ${String(policyQuery.data.autonomy_level)}`
            : policyQuery.isError
              ? "autonomy level unavailable"
              : "loading autonomy level"}
        </p>
      </header>

      <section aria-labelledby="overview-kpis-heading">
        <h2 id="overview-kpis-heading" className="sr-only">
          Savings KPIs
        </h2>
        {summaryQuery.isPending ? (
          <p className="text-xs text-mut">Loading savings summary</p>
        ) : null}
        {summaryQuery.isError ? (
          <p role="alert" className="text-xs text-bad">
            {errorTitle(summaryQuery.error, "The savings summary could not be loaded")}
          </p>
        ) : null}
        {summaryQuery.data ? <Kpis summary={summaryQuery.data} /> : null}
      </section>

      <div className="grid gap-7 lg:grid-cols-2">
        <TopOpportunities
          opportunities={opportunitiesQuery.data ?? []}
          loading={opportunitiesQuery.isPending}
          {...(opportunitiesQuery.isError
            ? {
                error: errorTitle(
                  opportunitiesQuery.error,
                  "The opportunities could not be loaded",
                ),
              }
            : {})}
        />
        <NeedsYou
          approvals={approvalsQuery.data ?? []}
          counters={counters}
          reviews={reviewQuery.data ?? []}
          members={members}
          loading={
            approvalsQuery.isPending ||
            negotiationsQuery.isPending ||
            reviewQuery.isPending
          }
          errors={needsYouErrors}
        />
      </div>

      <RecentActivity
        runs={activityQuery.data ?? []}
        loading={activityQuery.isPending}
        {...(activityQuery.isError
          ? {
              error: errorTitle(
                activityQuery.error,
                "Recent AI activity could not be loaded",
              ),
            }
          : {})}
      />
    </div>
  );
}
