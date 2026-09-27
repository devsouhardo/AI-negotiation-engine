import type { components } from "../apps/web/src/api/types";
import type { Api } from "./helpers/api";

export const routeParams = {
  "/contracts/$id": "contractId",
  "/documents/$id/map": "documentId",
  "/items/$id": "itemId",
  "/negotiations/$id": "negotiationId",
  "/suppliers/$id": "supplierId",
} as const satisfies Record<string, keyof RouteParamIds>;

export type RouteParamIds = {
  contractId: string;
  documentId: string;
  itemId: string;
  negotiationId: string;
  rfqId: string;
  supplierId: string;
};

function firstId<T extends { id: string }>(items: readonly T[], endpoint: string): string {
  const id = items[0]?.id;
  if (id === undefined) throw new Error(`Route sweep requires a seeded id from ${endpoint}`);
  return id;
}

function firstPageId<T extends { items: readonly { id: string }[] }>(page: T, endpoint: string): string {
  return firstId(page.items, endpoint);
}

export async function fetchRouteParamIds(api: Api): Promise<Omit<RouteParamIds, "documentId">> {
  const [suppliers, items, contracts, negotiations, rfqs] = await Promise.all([
    api.json<components["schemas"]["Page_SupplierOut_"]>("GET", "/suppliers?limit=1"),
    api.json<components["schemas"]["CanonicalItemPage"]>("GET", "/items?limit=1"),
    api.json<components["schemas"]["ContractPage"]>("GET", "/contracts?limit=1"),
    api.json<components["schemas"]["NegotiationPage"]>("GET", "/negotiations"),
    api.json<components["schemas"]["RfqPage"]>("GET", "/rfqs?limit=1"),
  ]);

  return {
    contractId: firstPageId(contracts, "/contracts"),
    itemId: firstPageId(items, "/items"),
    negotiationId: firstPageId(negotiations, "/negotiations"),
    rfqId: firstPageId(rfqs, "/rfqs"),
    supplierId: firstPageId(suppliers, "/suppliers"),
  };
}

export function resolveRoutePath(template: string, ids: RouteParamIds): string {
  if (template.includes("$id")) {
    const param = routeParams[template as keyof typeof routeParams];
    if (param === undefined) throw new Error(`Route sweep has no seeded id mapping for ${template}`);
    return template.replaceAll("$id", ids[param]);
  }
  if (template === "/compare") return `${template}?rfqId=${encodeURIComponent(ids.rfqId)}`;
  return template;
}
