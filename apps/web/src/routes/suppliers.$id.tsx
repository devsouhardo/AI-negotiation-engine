import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { createFileRoute } from "@tanstack/react-router";
import { useEffect, useState } from "react";
import type { ReactElement } from "react";

import { isApiError, isNotFoundError } from "@/api/client";
import type { components } from "@/api/types";
import { DoNotCiteToggle } from "@/components/DoNotCiteToggle";
import { NotFoundState } from "@/components/NotFoundState";
import { buttonClass } from "@/components/ui/button";
import { EmptyState, ErrorState, Skeleton } from "@/components/ui/states";
import { apiClient } from "@/lib/apiClient";
import { isAdmin, useRole } from "@/lib/auth";
import { formatMoney, formatPercent } from "@/lib/format";
import { documentKindText } from "@/lib/reasonCodes";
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

// Contract dates are calendar days: never shifted by a timezone.
function contractDay(value: string | null): string {
  return value === null ? NOT_AVAILABLE : formatTenantDay(value, undefined);
}

function BackLink(): ReactElement {
  return (
    <a className="text-xs text-mut underline hover:text-fg" href="/suppliers">
      Back to suppliers
    </a>
  );
}

/** The figures strip and the two lists, held in shape until the profile arrives. */
function ProfileSkeleton(): ReactElement {
  return (
    <div role="status" aria-label="Loading supplier details" className="mt-5">
      <div className="grid grid-cols-2 gap-x-8 gap-y-4 border-b border-line pb-5 sm:grid-cols-4">
        {[0, 1, 2, 3].map((cell) => (
          <div key={cell} className="grid gap-2">
            <Skeleton className="h-2.5 w-16" />
            <Skeleton className="h-3 w-24" />
          </div>
        ))}
      </div>
      <Skeleton className="mt-6 h-2.5 w-20" />
      <Skeleton className="mt-3 h-2.5 w-64 max-w-full" />
      <Skeleton className="mt-6 h-2.5 w-20" />
      <Skeleton className="mt-3 h-2.5 w-full" />
      <Skeleton className="mt-3 h-2.5 w-4/5" />
    </div>
  );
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
    return (
      <section aria-label="Supplier" className="max-w-5xl">
        <BackLink />
        <div className="mt-4 border-b border-line pb-4">
          <Skeleton className="mt-1 h-5 w-56 max-w-full" />
        </div>
        <ProfileSkeleton />
      </section>
    );
  if (supplierQuery.isError && supplierQuery.data === undefined) {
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
      <section aria-label="Supplier" className="max-w-5xl">
        <BackLink />
        <ErrorState
          message={`Couldn't load this supplier: ${errorTitle(supplierQuery.error)}.`}
          onRetry={() => void supplierQuery.refetch()}
        />
      </section>
    );
  }
  const supplier = supplierQuery.data;
  const profile = profileQuery.data;

  return (
    <section aria-labelledby="supplier-heading" className="max-w-5xl">
      <BackLink />
      {supplierQuery.isError ? (
        <ErrorState
          message={`Couldn't refresh this supplier: ${errorTitle(supplierQuery.error)}.`}
          stale
          onRetry={() => void supplierQuery.refetch()}
        />
      ) : null}
      <div className="mt-4 flex flex-wrap items-end justify-between gap-4 border-b border-line pb-4">
        <div>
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
          <p className="mt-1 text-[11px] text-ok">
            Audit note: applies to supplier-facing messages
          </p>
        ) : null}
        {toggleMutation.isError ? (
          <p role="alert" className="mt-1 text-xs text-bad">
            {errorTitle(toggleMutation.error)}
          </p>
        ) : null}
      </div>

      {profileQuery.isPending ? <ProfileSkeleton /> : null}
      {profileQuery.isError ? (
        <ErrorState
          message={`Couldn't load spend, contacts and contracts: ${errorTitle(profileQuery.error)}.`}
          stale={profile !== undefined}
          onRetry={() => void profileQuery.refetch()}
        />
      ) : null}
      {profile !== undefined ? (
        <>
          <dl className="mt-5 grid grid-cols-2 gap-x-8 gap-y-4 border-b border-line pb-5 text-xs sm:grid-cols-4">
            <div>
              <dt className="text-mut">Spend, last 12 months</dt>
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
              <dt className="text-mut">Invoices, last 12 months</dt>
              <dd className="mt-1">{profile.invoice_count_12m}</dd>
            </div>
            <div>
              <dt className="text-mut">Items bought</dt>
              <dd className="mt-1">{profile.item_count}</dd>
            </div>
            <div>
              <dt className="text-mut">Open questions</dt>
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
              <p className="mt-2 text-xs text-mut">
                No contacts yet. APRON adds one when this supplier emails you.
              </p>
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
              <EmptyState
                title="No contracts yet."
                reason="Upload this supplier's contract and APRON checks every price and ask against its terms."
                actions={
                  <a className={buttonClass("secondary", "sm")} href="/contracts">
                    Upload a contract
                  </a>
                }
              />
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
                      <th className="py-2 pr-4 font-normal">Contract</th>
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
                          <a className="underline hover:text-fg" href={`/contracts/${contract.id}`}>
                            {contract.reference ??
                              `Effective ${contractDay(contract.effective_at)}`}
                          </a>
                        </td>
                        <td className="whitespace-nowrap py-2 pr-4">
                          {contractDay(contract.effective_at)}
                        </td>
                        <td className="whitespace-nowrap py-2 pr-4">
                          {contractDay(contract.expires_at)}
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
                              className="mt-1 block text-mut"
                              data-expiry-state="renewed"
                            >
                              auto-renewed to {contractDay(contract.renewed_until)}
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
              <dt className="text-mut">Last document type</dt>
              <dd className="mt-1">
                {profile.last_document_kind === null
                  ? NOT_AVAILABLE
                  : documentKindText(profile.last_document_kind)}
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
