import { queryOptions } from "@tanstack/react-query";

import type { components } from "@/api/types";
import { apiClient } from "@/lib/apiClient";

type Schemas = components["schemas"];

// The journey sidebar's live sentences (#771). Keys and shapes match the screens that
// already load the same lists, so one fetch feeds both and invalidations reach both.
const LIVE = { refetchInterval: 30_000, refetchOnWindowFocus: true } as const;

export const documentCountsQuery = queryOptions({
  queryKey: ["documents", "counts"],
  queryFn: async (): Promise<Schemas["DocumentCounts"]> => {
    const { data } = await apiClient.GET("/documents/counts");
    if (data === undefined) throw new Error("No document counts returned");
    return data;
  },
  refetchOnWindowFocus: true,
  // Poll faster while files are moving through the pipeline.
  refetchInterval: (query) => ((query.state.data?.working ?? 0) > 0 ? 5_000 : 30_000),
});

export const openReviewQuery = queryOptions({
  queryKey: ["review", "open"],
  queryFn: async (): Promise<Schemas["ReviewItemOut"][]> => {
    const { data } = await apiClient.GET("/review", { params: { query: { status: "open" } } });
    return data ?? [];
  },
  ...LIVE,
});

export const openOpportunitiesCountQuery = queryOptions({
  queryKey: ["opportunities", "count"],
  queryFn: async (): Promise<number> => {
    const { data } = await apiClient.GET("/opportunities", {
      params: { query: { status: "open", limit: 1, offset: 0 } },
    });
    return data?.total ?? 0;
  },
  ...LIVE,
});

export const negotiationsQuery = queryOptions({
  queryKey: ["negotiations"],
  queryFn: async (): Promise<Schemas["NegotiationOut"][]> => {
    const { data } = await apiClient.GET("/negotiations");
    return data?.items ?? [];
  },
  ...LIVE,
});

export const pendingApprovalsQuery = queryOptions({
  queryKey: ["approvals", "pending"],
  queryFn: async (): Promise<Schemas["ApprovalOut"][]> => {
    const { data } = await apiClient.GET("/approvals", { params: { query: { status: "pending" } } });
    return data ?? [];
  },
  ...LIVE,
});

export const savingsSummaryQuery = queryOptions({
  queryKey: ["savings-summary"],
  queryFn: async (): Promise<Schemas["SavingsSummary"]> => {
    const { data } = await apiClient.GET("/savings/summary");
    if (data === undefined) throw new Error("The API returned no savings summary");
    return data;
  },
  ...LIVE,
});
