import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { createFileRoute } from "@tanstack/react-router";
import { useEffect, useState } from "react";
import type { ReactElement } from "react";

import { isApiError, isNotFoundError } from "@/api/client";
import type { components } from "@/api/types";
import { DoNotCiteToggle } from "@/components/DoNotCiteToggle";
import { NotFoundState } from "@/components/NotFoundState";
import { apiClient } from "@/lib/apiClient";
import { isAdmin, useRole } from "@/lib/auth";
import { formatMoney, formatPercent } from "@/lib/format";
import { SupplierScore, usePolicy } from "./suppliers.index";
import { formatTenantDay, useTenantTimezone } from "@/lib/tenantTime";

type Supplier = components["schemas"]["SupplierOut"];
type SupplierProfile = components["schemas"]["SupplierProfile"];

const NOT_AVAILABLE = "\u2003";

function errorTitle(error: unknown): string {
  if (isApiError(error)) return error.title;
  if (error instanceof Error && error.message.trim() !== "")
    return error.message;
  return "The supplier profile could not be loaded";
}

function formatDate(value: string | null, timezone: string | undefined): string {
  return value === null ? NOT_AVAILABLE : formatTenantDay(value, timezone);
}

function label(value: string): string {
  return value.replaceAll("_", " ");
}

export const Route = createFileRoute("/suppliers/$id")({
  component: SupplierDetailPage,
});

export function SupplierDetailPage(): ReactElement {
  const timezone = useTenantTimezone();
  const { id } = Route.useParams();
  const role = useRole();
  const queryClient = useQueryClient();
  const [auditNote, setAuditNote] = useState(false);

  useEffect(() => {
    document.title = "Supplier · APRON";
  }, []);

  const scoreMinimum = usePolicy().data?.min_supplier_score;
  const supplierQuery = useQuery({
    queryKey: ["supplier", id],
    queryFn: async (): Promise<Supplier> => {
      const { data } = await apiClient.GET("/suppliers/{supplier_id}", {
        params: { path: { supplier_id: id } },
      });
      if (data === undefined) throw new Error("The API returned no supplier");
      return data;
    },
  });
  const profileQuery = useQuery({
    queryKey: ["supplier-profile", id],
    queryFn: async (): Promise<SupplierProfile> => {
      const { data } = await apiClient.GET("/suppliers/{supplier_id}/profile", {
        params: { path: { supplier_id: id } },
      });
      if (data === undefined)
        throw new Error("The API returned no supplier profile");
      return data;
    },
  });

  const toggleMutation = useMutation({
    mutationFn: async (doNotCite: boolean): Promise<Supplier> => {
      const { data } = await apiClient.PATCH("/suppliers/{supplier_id}", {
        params: { path: { supplier_id: id } },
        body: { do_not_cite: doNotCite },
      });
      if (data === undefined) throw new Error("The API returned no supplier");
      return data;
    },
    onSuccess: () => {
      setAuditNote(true);
      void queryClient.invalidateQueries({ queryKey: ["supplier", id] });
      void queryClient.invalidateQueries({
        queryKey: ["supplier-profile", id],
      });
      void queryClient.invalidateQueries({ queryKey: ["suppliers"] });
    },
  });

  if (supplierQuery.isPending)
    return <p className="text-xs text-mut">Loading supplier</p>;
  if (supplierQuery.isError) {
    if (isNotFoundError(supplierQuery.error)) {
      return (
        <NotFoundState
          noun="supplier"
          backHref="/suppliers"
          backLabel="Back to suppliers"
        />
      );
    }
    return (
      <p role="alert" className="text-xs text-bad">
        {errorTitle(supplierQuery.error)}
      </p>
    );
  }
  const supplier = supplierQuery.data;
  const profile = profileQuery.data;

  return (
    <section aria-labelledby="supplier-heading" className="max-w-5xl">
      <a className="text-xs text-mut underline" href="/suppliers">
        Back to suppliers
      </a>
      <div className="mt-4 flex flex-wrap items-end justify-between gap-4 border-b border-line pb-4">
        <div>
          <p className="font-mono text-[11px] text-mut">{supplier.id}</p>
          <h1 id="supplier-heading" className="mt-1 text-lg font-semibold">
            {supplier.name}
          </h1>
        </div>
        <div>
          <p className="text-xs text-mut">Score</p>
          <p className="text-base">
            <SupplierScore score={supplier.score} minimum={scoreMinimum} />
          </p>
        </div>
      </div>

      <div className="mt-5 border-b border-line pb-5">
        <DoNotCiteToggle
          busy={toggleMutation.isPending}
          checked={supplier.do_not_cite}
          disabled={!isAdmin(role)}
          supplierName={supplier.name}
          onChange={(doNotCite) => {
            toggleMutation.mutate(doNotCite);
          }}
        />
        {auditNote ? (
          <p className="mt-1 text-[10px] text-ok">
            Audit note: applies to supplier-facing messages
          </p>
        ) : null}
        {toggleMutation.isError ? (
          <p role="alert" className="mt-1 text-xs text-bad">
            {errorTitle(toggleMutation.error)}
          </p>
        ) : null}
      </div>

      {profileQuery.isPending ? (
        <p className="mt-5 text-xs text-mut">Loading supplier aggregates</p>
      ) : null}
      {profileQuery.isError ? (
        <p role="alert" className="mt-5 text-xs text-bad">
          {errorTitle(profileQuery.error)}
        </p>
      ) : null}
      {profile !== undefined ? (
        <>
          <dl className="mt-5 grid grid-cols-2 gap-x-8 gap-y-4 border-b border-line pb-5 text-xs sm:grid-cols-4">
            <div>
              <dt className="text-mut">Spend 12m</dt>
              <dd className="mt-1">
                {Object.entries(profile.spend_12m).length === 0
                  ? NOT_AVAILABLE
                  : Object.entries(profile.spend_12m)
                      .map(
                        ([currency, amount]) => formatMoney(amount, currency),
                      )
                      .join(", ")}
              </dd>
            </div>
            <div>
              <dt className="text-mut">Invoices 12m</dt>
              <dd className="mt-1">{profile.invoice_count_12m}</dd>
            </div>
            <div>
              <dt className="text-mut">Distinct items</dt>
              <dd className="mt-1">{profile.item_count}</dd>
            </div>
            <div>
              <dt className="text-mut">Open review items</dt>
              <dd className="mt-1">{profile.open_review_items}</dd>
            </div>
          </dl>

          <section aria-labelledby="supplier-contact-heading" className="mt-6">
            <h2
              id="supplier-contact-heading"
              className="text-xs font-semibold uppercase tracking-wide"
            >
              Contacts
            </h2>
            {profile.contacts.length === 0 ? (
              <p className="mt-2 text-xs text-mut">No contacts recorded.</p>
            ) : (
              <ul className="mt-2 grid gap-1 text-xs">
                {profile.contacts.map((contact) => (
                  <li key={contact.id}>
                    {contact.name === null ? NOT_AVAILABLE : `${contact.name} `}
                    <span className="font-mono text-mut">{contact.email}</span>
                  </li>
                ))}
              </ul>
            )}
          </section>

          <section aria-labelledby="supplier-contract-heading" className="mt-6">
            <h2
              id="supplier-contract-heading"
              className="text-xs font-semibold uppercase tracking-wide"
            >
              Contracts
            </h2>
            {profile.contracts.length === 0 ? (
              <p className="mt-2 text-xs text-mut">No contracts recorded.</p>
            ) : (
              <div
                className="mt-2 overflow-x-auto"
                tabIndex={0}
                aria-label="Supplier contracts"
              >
                {/* Focusable so a keyboard can scroll the table sideways (axe scrollable-region-focusable). */}
                <table className="w-full border-collapse text-xs">
                  <thead>
                    <tr className="border-b border-line text-left text-mut">
                      <th className="py-2 pr-4 font-normal">ID</th>
                      <th className="py-2 pr-4 font-normal">Effective</th>
                      <th className="py-2 pr-4 font-normal">Expires</th>
                      <th className="py-2 pr-4 font-normal">Confidentiality</th>
                      <th className="py-2 font-normal">Price cap</th>
                    </tr>
                  </thead>
                  <tbody>
                    {profile.contracts.map((contract) => (
                      <tr key={contract.id} className="border-b border-line/60">
                        <td className="py-2 pr-4 font-mono text-mut">
                          {contract.id.slice(0, 8)}
                        </td>
                        <td className="py-2 pr-4">{contract.effective_at}</td>
                        <td className="py-2 pr-4">
                          {contract.expires_at ?? NOT_AVAILABLE}
                          {contract.expiry_status === "expired" ? (
                            <span
                              className="mt-1 block font-medium text-bad"
                              data-expiry-state="expired"
                            >
                              expired
                            </span>
                          ) : null}
                          {contract.expiry_status === "auto_renewed" ? (
                            <span
                              className="mt-1 block font-medium text-warn"
                              data-expiry-state="renewed"
                            >
                              auto-renewed to {contract.renewed_until}
                            </span>
                          ) : null}
                          {contract.renewal_notice_missed ? (
                            <span
                              className="mt-1 block font-medium text-bad"
                              data-expiry-state="missed"
                            >
                              notice window missed
                            </span>
                          ) : null}
                        </td>
                        <td className="py-2 pr-4">
                          {contract.has_confidentiality ? "yes" : "no"}
                        </td>
                        <td className="py-2">
                          {contract.price_cap_pct === null
                            ? NOT_AVAILABLE
                            : formatPercent(contract.price_cap_pct)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          <dl className="mt-6 grid grid-cols-2 gap-x-8 gap-y-4 border-t border-line pt-5 text-xs sm:grid-cols-3">
            <div>
              <dt className="text-mut">Last document</dt>
              <dd className="mt-1">{formatDate(profile.last_document_at, timezone)}</dd>
            </div>
            <div>
              <dt className="text-mut">Document kind</dt>
              <dd className="mt-1">
                {profile.last_document_kind === null
                  ? NOT_AVAILABLE
                  : label(profile.last_document_kind)}
              </dd>
            </div>
            <div>
              <dt className="text-mut">Categories</dt>
              <dd
                className="mt-1"
                title="Category aggregate is not returned by the supplier API"
              >
                {NOT_AVAILABLE}
              </dd>
            </div>
          </dl>
        </>
      ) : null}
    </section>
  );
}
