import {
  keepPreviousData,
  useMutation,
  useQueries,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { createFileRoute } from "@tanstack/react-router";
import { useEffect, useMemo, useState } from "react";
import type { ReactElement } from "react";

import type { components } from "@/api/types";
import { isApiError } from "@/api/client";
import { DoNotCiteToggle } from "@/components/DoNotCiteToggle";
import { buttonClass } from "@/components/ui/button";
import { EmptyState, ErrorState, SkeletonRows } from "@/components/ui/states";
import { apiClient } from "@/lib/apiClient";
import { isAdmin, useRole } from "@/lib/auth";
import { formatMoney, formatNumber } from "@/lib/format";
import { documentKindText } from "@/lib/reasonCodes";
import { formatTenantDay, useTenantTimezone } from "@/lib/tenantTime";

type Supplier = components["schemas"]["SupplierOut"];
type SupplierProfile = components["schemas"]["SupplierProfile"];
type NegotiationPolicy = components["schemas"]["NegotiationPolicyRead"];

const NOT_AVAILABLE = "\u2003";

function errorTitle(error: unknown): string {
  if (isApiError(error)) return error.title;
  if (error instanceof Error && error.message.trim() !== "")
    return error.message;
  return "The supplier action could not be completed";
}

function formatDate(value: string | null, timezone: string | undefined): string {
  return value === null ? NOT_AVAILABLE : formatTenantDay(value, timezone);
}

function missingField(title: string): ReactElement {
  return <span title={title}>{NOT_AVAILABLE}</span>;
}

// Reads the tenant's negotiation policy; the score minimum colors supplier scores.
export function usePolicy() {
  return useQuery({
    queryKey: ["policy"],
    queryFn: async (): Promise<NegotiationPolicy> => {
      const { data } = await apiClient.GET("/policy");
      if (data === undefined) throw new Error("The API returned no policy");
      return data;
    },
  });
}

export function SupplierScore({
  score,
  minimum,
}: {
  score: string | null;
  minimum?: number | undefined;
}): ReactElement {
  if (score === null) return <span>{NOT_AVAILABLE}</span>;
  const belowMinimum = minimum !== undefined && Number(score) < minimum;
  return (
    <span
      className={belowMinimum ? "text-bad" : undefined}
      title={
        belowMinimum ? `Below policy minimum ${String(minimum)}` : undefined
      }
    >
      {formatNumber(score)}
    </span>
  );
}

export const Route = createFileRoute("/suppliers/")({
  component: SuppliersPage,
});

export function SuppliersPage(): ReactElement {
  const timezone = useTenantTimezone();
  const role = useRole();
  const queryClient = useQueryClient();
  const [search, setSearch] = useState("");
  const [auditNotes, setAuditNotes] = useState<ReadonlySet<string>>(new Set());

  useEffect(() => {
    document.title = "Suppliers · APRON";
  }, []);

  const suppliersQuery = useQuery({
    queryKey: ["suppliers", "index", search],
    queryFn: async (): Promise<Supplier[]> => {
      const query =
        search === ""
          ? { limit: 200, offset: 0 }
          : { limit: 200, offset: 0, q: search };
      const { data } = await apiClient.GET("/suppliers", { params: { query } });
      return data?.items ?? [];
    },
    // Typing a search keeps the last rows on screen instead of flashing a skeleton.
    placeholderData: keepPreviousData,
  });

  const suppliers = useMemo(
    () => suppliersQuery.data ?? [],
    [suppliersQuery.data],
  );
  const scoreMinimum = usePolicy().data?.min_supplier_score;
  const profileQueries = useQueries({
    queries: suppliers.map((supplier) => ({
      queryKey: ["supplier-profile", supplier.id],
      queryFn: async (): Promise<SupplierProfile> => {
        const { data } = await apiClient.GET(
          "/suppliers/{supplier_id}/profile",
          {
            params: { path: { supplier_id: supplier.id } },
          },
        );
        if (data === undefined)
          throw new Error("The API returned no supplier profile");
        return data;
      },
    })),
  });
  const profiles = useMemo(() => {
    const result = new Map<string, SupplierProfile>();
    suppliers.forEach((supplier, index) => {
      const profile = profileQueries[index]?.data;
      if (profile !== undefined) result.set(supplier.id, profile);
    });
    return result;
  }, [profileQueries, suppliers]);

  const toggleMutation = useMutation({
    mutationFn: async ({
      supplierId,
      doNotCite,
    }: {
      supplierId: string;
      doNotCite: boolean;
    }): Promise<Supplier> => {
      const { data } = await apiClient.PATCH("/suppliers/{supplier_id}", {
        params: { path: { supplier_id: supplierId } },
        body: { do_not_cite: doNotCite },
      });
      if (data === undefined) throw new Error("The API returned no supplier");
      return data;
    },
    onSuccess: (_supplier, variables) => {
      setAuditNotes((current) => new Set(current).add(variables.supplierId));
      void queryClient.invalidateQueries({ queryKey: ["suppliers"] });
      void queryClient.invalidateQueries({
        queryKey: ["supplier-profile", variables.supplierId],
      });
    },
  });

  return (
    <section aria-labelledby="suppliers-heading" className="max-w-[1500px]">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 id="suppliers-heading" className="text-lg font-semibold">
            Suppliers
          </h1>
          <p className="mt-1 text-xs text-mut">
            Who you buy from, what you spend with them, and whether their prices
            may be quoted to other suppliers.
          </p>
        </div>
        <label className="grid gap-1 text-[11px] text-mut">
          Search suppliers
          <input
            aria-label="Search suppliers"
            className="w-64 max-w-full rounded-md border border-line bg-bg px-2 py-1 text-xs text-fg"
            type="search"
            value={search}
            onChange={(event) => {
              setSearch(event.target.value);
            }}
          />
        </label>
      </div>

      {suppliersQuery.isError ? (
        <ErrorState
          message={`Couldn't load suppliers: ${errorTitle(suppliersQuery.error)}.`}
          stale={suppliersQuery.data !== undefined}
          onRetry={() => void suppliersQuery.refetch()}
        />
      ) : null}
      {suppliersQuery.isPending ? (
        <SkeletonRows label="Loading suppliers" columns={6} />
      ) : null}
      {suppliersQuery.isSuccess && suppliers.length === 0 ? (
        search === "" ? (
          <EmptyState
            title="No suppliers yet."
            reason="A supplier appears when APRON reads a quote, invoice or contract from them."
            actions={
              <a className={buttonClass("primary", "sm")} href="/documents">
                Upload a document
              </a>
            }
          />
        ) : (
          <EmptyState
            title="No suppliers match this search."
            reason={`Nothing is named like "${search}".`}
            actions={
              <button
                type="button"
                className={buttonClass("secondary", "sm")}
                onClick={() => {
                  setSearch("");
                }}
              >
                Clear search
              </button>
            }
          />
        )
      ) : null}

      {suppliers.length > 0 ? (
        <div
          className="mt-6 overflow-x-auto"
          tabIndex={0}
          aria-label="Suppliers"
        >
          {/* Focusable so a keyboard can scroll the table sideways (axe scrollable-region-focusable). */}
          <table className="w-full border-collapse text-xs">
            <thead>
              <tr className="border-b border-line text-left text-mut">
                <th className="py-2 pr-4 font-normal">Supplier</th>
                <th className="py-2 pr-4 text-right font-normal">Score</th>
                <th className="py-2 pr-4 text-right font-normal">Spend, 12 months</th>
                <th className="py-2 pr-4 text-right font-normal">Items</th>
                <th className="py-2 pr-4 font-normal">Categories</th>
                <th className="py-2 pr-4 font-normal">Contract</th>
                <th className="py-2 pr-4 font-normal">Do not cite</th>
                <th className="py-2 pr-4 font-normal">Contact</th>
                <th className="py-2 font-normal">Last document</th>
              </tr>
            </thead>
            <tbody>
              {suppliers.map((supplier) => {
                const profile = profiles.get(supplier.id);
                const contact =
                  profile?.contacts[0]?.email ?? supplier.contacts[0]?.email;
                const contracts = profile?.contracts ?? [];
                const mutationBusy =
                  toggleMutation.isPending &&
                  toggleMutation.variables.supplierId === supplier.id;
                const mutationError =
                  toggleMutation.error !== null &&
                  toggleMutation.variables.supplierId === supplier.id
                    ? errorTitle(toggleMutation.error)
                    : null;
                return (
                  <tr
                    key={supplier.id}
                    data-testid={`supplier-row-${supplier.id}`}
                    className="border-b border-line/60 align-top"
                  >
                    <td className="py-3 pr-4">
                      <a
                        className="underline"
                        href={`/suppliers/${supplier.id}`}
                      >
                        {supplier.name}
                      </a>
                    </td>
                    <td className="py-3 pr-4 text-right">
                      <SupplierScore
                        score={supplier.score}
                        minimum={scoreMinimum}
                      />
                    </td>
                    <td className="whitespace-nowrap py-3 pr-4 text-right">
                      {profile === undefined
                        ? missingField("Supplier profile is loading")
                        : Object.entries(profile.spend_12m).length === 0
                          ? missingField(
                              "No invoice spend in the supplier profile",
                            )
                          : Object.entries(profile.spend_12m)
                              .map(
                                ([currency, amount]) =>
                                  formatMoney(amount, currency),
                              )
                              .join(", ")}
                    </td>
                    <td className="py-3 pr-4 text-right">
                      {profile === undefined
                        ? missingField("Supplier profile is loading")
                        : profile.item_count}
                    </td>
                    <td className="py-3 pr-4">
                      {missingField(
                        "Category aggregate is not returned by the supplier API",
                      )}
                    </td>
                    <td className="py-3 pr-4">
                      {contracts.length === 0
                        ? missingField(
                            "No contracts are returned by the supplier profile",
                          )
                        : contracts.map((contract) => (
                            <a
                              key={contract.id}
                              className="mr-2 underline"
                              href={`/contracts/${contract.id}`}
                            >
                              {contract.reference ??
                                // Contract dates are calendar days: never shifted by a timezone.
                                `Effective ${formatTenantDay(contract.effective_at, undefined)}`}
                            </a>
                          ))}
                    </td>
                    <td className="min-w-72 py-3 pr-4">
                      <DoNotCiteToggle
                        busy={mutationBusy}
                        checked={supplier.do_not_cite}
                        disabled={!isAdmin(role)}
                        supplierName={supplier.name}
                        onChange={(doNotCite) => {
                          toggleMutation.mutate({
                            supplierId: supplier.id,
                            doNotCite,
                          });
                        }}
                      />
                      {auditNotes.has(supplier.id) ? (
                        <p className="mt-1 text-[11px] text-ok">
                          Audit note: applies to supplier-facing messages
                        </p>
                      ) : null}
                      {mutationError ? (
                        <p role="alert" className="mt-1 text-[10px] text-bad">
                          {mutationError}
                        </p>
                      ) : null}
                    </td>
                    <td className="whitespace-nowrap py-3 pr-4 font-mono text-[11px] text-mut">
                      {contact ??
                        missingField(
                          "No contact is returned by the supplier profile",
                        )}
                    </td>
                    <td className="whitespace-nowrap py-3 text-mut">
                      {profile === undefined
                        ? missingField("Supplier profile is loading")
                        : `${formatDate(profile.last_document_at, timezone)}${profile.last_document_kind === null ? "" : ` · ${documentKindText(profile.last_document_kind)}`}`}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      ) : null}
    </section>
  );
}
