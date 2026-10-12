import { queryOptions } from "@tanstack/react-query";

import type { components } from "@/api/types";
import { apiClient } from "@/lib/apiClient";

type Schemas = components["schemas"];
export type SupplierList = Schemas["SupplierList"];
export type SupplierRow = Schemas["SupplierListRow"];
export type SupplierProfile = Schemas["SupplierProfile"];
export type SupplierPrice = Schemas["SupplierPrice"];

/** Every supplier, biggest spend first; the list and the record's score read the same cache. */
export const supplierOverviewQuery = queryOptions({
  queryKey: ["suppliers", "overview"],
  queryFn: async (): Promise<SupplierList> => {
    const { data } = await apiClient.GET("/suppliers/overview");
    if (data === undefined) throw new Error("No suppliers returned");
    return data;
  },
});

export function supplierProfileQuery(id: string) {
  return queryOptions({
    queryKey: ["supplier-profile", id],
    queryFn: async (): Promise<SupplierProfile> => {
      const { data } = await apiClient.GET("/suppliers/{supplier_id}/profile", {
        params: { path: { supplier_id: id } },
      });
      if (data === undefined) throw new Error("No supplier profile returned");
      return data;
    },
  });
}

export function supplierPricesQuery(id: string) {
  return queryOptions({
    queryKey: ["supplier-prices", id],
    queryFn: async (): Promise<SupplierPrice[]> => {
      const { data } = await apiClient.GET("/suppliers/{supplier_id}/prices", {
        params: { path: { supplier_id: id } },
      });
      if (data === undefined) throw new Error("No supplier prices returned");
      return data;
    },
  });
}

/** The newest documents from one supplier; `total` is how many there are in all. */
export function supplierDocumentsQuery(id: string) {
  return queryOptions({
    queryKey: ["documents", "supplier", id],
    queryFn: async (): Promise<Schemas["DocumentPage"]> => {
      const { data } = await apiClient.GET("/documents", {
        params: { query: { supplier_id: id, limit: 4, offset: 0 } },
      });
      if (data === undefined) throw new Error("No documents returned");
      return data;
    },
  });
}

/** "1 item", "3 items". */
export function plural(count: number, noun: string): string {
  return `${count.toString()} ${noun}${count === 1 ? "" : "s"}`;
}
