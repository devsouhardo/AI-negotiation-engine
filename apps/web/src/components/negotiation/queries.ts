import { queryOptions } from "@tanstack/react-query";

import type { components } from "@/api/types";
import { apiClient } from "@/lib/apiClient";

type Schemas = components["schemas"];

// Shared by the workspace and the approvals cards: one key per record keeps their caches
// and invalidations in sync. ["supplier", id] is the supplier page's own key.

export const negotiationQuery = (id: string) =>
  queryOptions({
    queryKey: ["negotiation", id],
    queryFn: async (): Promise<Schemas["NegotiationDetailOut"]> => {
      const { data } = await apiClient.GET("/negotiations/{negotiation_id}", {
        params: { path: { negotiation_id: id } },
      });
      if (data === undefined) throw new Error("The API returned no negotiation");
      return data;
    },
    staleTime: 0,
    refetchOnWindowFocus: true,
    // The draft_ask job writes the ask after POST /draft answers (#754).
    refetchInterval: (query) => (query.state.data?.drafting ? 2000 : false),
  });

export const supplierQuery = (id: string) =>
  queryOptions({
    queryKey: ["supplier", id],
    queryFn: async (): Promise<Schemas["SupplierOut"]> => {
      const { data } = await apiClient.GET("/suppliers/{supplier_id}", {
        params: { path: { supplier_id: id } },
      });
      if (data === undefined) throw new Error("The API returned no supplier");
      return data;
    },
  });

export const negotiationAuditQuery = (id: string) =>
  queryOptions({
    queryKey: ["activity-audit", "negotiation", id],
    queryFn: async (): Promise<Schemas["AuditPage"]> => {
      const { data } = await apiClient.GET("/activity/audit", {
        params: { query: { entity_type: "negotiation", entity_id: id } },
      });
      if (data === undefined) throw new Error("The API returned no audit rows");
      return data;
    },
  });
