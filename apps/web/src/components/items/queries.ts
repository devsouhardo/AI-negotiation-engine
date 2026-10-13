import { queryOptions } from "@tanstack/react-query";

import type { components } from "@/api/types";
import { apiClient } from "@/lib/apiClient";

type Schemas = components["schemas"];
export type Item = Schemas["CanonicalItemListOut"];
export type ItemPack = Schemas["ItemPackOut"];
export type PriceHistory = Schemas["PriceHistory"];
export type Unmapped = Schemas["UnmappedCatalogItemOut"];

/** The item list, searched by name on the API (200 is its page limit). */
export function itemsQuery(search: string) {
  return queryOptions({
    queryKey: ["items", "index", search],
    queryFn: async (): Promise<Schemas["CanonicalItemPage"]> => {
      const query = search === "" ? { limit: 200, offset: 0 } : { limit: 200, offset: 0, q: search };
      const { data } = await apiClient.GET("/items", { params: { query } });
      if (data === undefined) throw new Error("The API returned no items");
      return data;
    },
  });
}

/** One item as listed (baseline, supplier count) with who confirmed each pack. Check's pack questions share the key. */
export function itemQuery(id: string) {
  return queryOptions({
    queryKey: ["item", id],
    queryFn: async (): Promise<Item> => {
      const { data } = await apiClient.GET("/items/{item_id}", { params: { path: { item_id: id } } });
      if (data === undefined) throw new Error("The API returned no item");
      return data;
    },
  });
}

/** An item's prices and monthly medians: the list's trend and the record's chart and table read one entry. */
export function priceHistoryQuery(id: string) {
  return queryOptions({
    queryKey: ["price-history", id],
    queryFn: async (): Promise<PriceHistory> => {
      const { data } = await apiClient.GET("/items/{item_id}/price-history", {
        params: { path: { item_id: id }, query: { limit: 100, offset: 0 } },
      });
      if (data === undefined) throw new Error("The API returned no price history");
      return data;
    },
  });
}

/** Supplier lines not matched to an item yet, each with its open match question in Check. */
export const unmappedQuery = queryOptions({
  queryKey: ["catalog-items", "unmapped"],
  queryFn: async (): Promise<Unmapped[]> => {
    const { data } = await apiClient.GET("/catalog-items/unmapped");
    return data ?? [];
  },
});
