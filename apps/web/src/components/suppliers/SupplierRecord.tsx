import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import type { ReactElement, ReactNode } from "react";

import { isNotFoundError } from "@/api/client";
import type { components } from "@/api/types";
import { DoNotCiteToggle } from "@/components/DoNotCiteToggle";
import { buttonClass } from "@/components/ui/button";
import { StatusDot } from "@/components/ui/status";
import { EmptyState, ErrorState, Skeleton } from "@/components/ui/states";
import { apiClient } from "@/lib/apiClient";
import { isAdmin, useRole } from "@/lib/auth";
import { formatMoney, formatNumber, formatPercent } from "@/lib/format";
import { openReviewQuery } from "@/lib/journeyQueries";
import { documentKindText } from "@/lib/reasonCodes";
import { failureReason, refreshFailed } from "@/lib/staleNote";
import { formatTenantDay, useTenantTimezone } from "@/lib/tenantTime";

import { supplierOverviewQuery, supplierProfileQuery, type SupplierProfile } from "./queries";
import { Section } from "./Section";
import { SupplierDocuments } from "./SupplierDocuments";
import { SupplierPrices } from "./SupplierPrices";

type ContractSummary = components["schemas"]["ContractSummary"];

function capitalized(text: string): string {
  return text.charAt(0).toUpperCase() + text.slice(1);
}

/**
 * Why Do not cite is on (or who turned it off), from the profile: a confidential contract
 * first, then the audit log's latest change. Undefined when nothing explains it.
 */
export function doNotCiteReason(profile: SupplierProfile, timezone: string | undefined): string | undefined {
  const on = profile.supplier.do_not_cite;
  const change = profile.do_not_cite_change;
  const since = change === null ? null : `${on ? "On" : "Off"} since ${formatTenantDay(change.at, timezone)}: `;
  const say = (text: string): string => (since === null ? capitalized(text) : since + text);
  if (on) {
    const confidential = profile.contracts.find((contract) => contract.has_confidentiality);
    if (confidential !== undefined) return say(`${confidential.reference ?? "a contract"} says pricing is confidential.`);
    if (change?.source === "person") return say(`set by ${change.actor_name ?? "an admin"}.`);
    if (change?.source === "contract") return say("a contract says pricing is confidential.");
    return say("new suppliers start not cited.");
  }
  if (change?.source === "person") return say(`set by ${change.actor_name ?? "an admin"}.`);
  return undefined;
}

/** Contract dates are calendar days: never shifted by a timezone. */
function contractDay(value: string): string {
  return formatTenantDay(value, undefined);
}

function Kpi({ label, children }: { label: string; children: ReactNode }): ReactElement {
  return (
    <div className="bg-bg px-3 py-2.5">
      <dt className="text-[10.5px] text-mut">{label}</dt>
      <dd className="mt-0.5">{children}</dd>
    </div>
  );
}

const FIGURE = "font-mono text-[15px] font-semibold tracking-tight";

function ContractRow({ contract }: { contract: ContractSummary }): ReactElement {
  const terms = [
    contract.price_cap_pct === null ? null : `price cap ${formatPercent(contract.price_cap_pct)}`,
    contract.has_confidentiality ? "confidential" : null,
  ].filter((term) => term !== null);
  // Two rows on a phone (reference and dates, then state and terms), one line from sm up.
  return (
    <li className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-0.5 border-b border-[#191919] py-2 sm:grid-cols-[64px_minmax(0,1.3fr)_minmax(0,1fr)_minmax(0,1fr)]">
      <Link
        to="/contracts/$id"
        params={{ id: contract.id }}
        className="font-mono underline decoration-[#555] underline-offset-2"
      >
        {contract.reference ?? "Contract"}
      </Link>
      <span>
        {contractDay(contract.effective_at)} to{" "}
        {contract.expires_at === null ? "no end date" : contractDay(contract.expires_at)}
      </span>
      <span>
        {contract.expiry_status === "expired" ? <StatusDot tone="bad">expired</StatusDot> : null}
        {contract.expiry_status === "auto_renewed" && contract.renewed_until !== null ? (
          <span className="text-mut">auto-renewed to {contractDay(contract.renewed_until)}</span>
        ) : null}
        {contract.renewal_notice_missed && contract.expiry_status !== "auto_renewed" ? (
          <StatusDot tone="bad">notice window missed</StatusDot>
        ) : null}
      </span>
      <span className="text-mut">{terms.join(" · ")}</span>
    </li>
  );
}

function RecordSkeleton(): ReactElement {
  return (
    <div role="status" aria-label="Loading supplier" className="px-[22px] py-[18px]">
      <Skeleton className="h-4 w-56 max-w-full" />
      <Skeleton className="mt-2 h-2.5 w-40" />
      <Skeleton className="mt-4 h-14 w-full" />
      <div className="mt-3.5 grid grid-cols-2 gap-3 sm:grid-cols-4">
        {[0, 1, 2, 3].map((cell) => (
          <div key={cell} className="grid gap-2">
            <Skeleton className="h-2.5 w-16" />
            <Skeleton className="h-3 w-20" />
          </div>
        ))}
      </div>
      <Skeleton className="mt-6 h-2.5 w-24" />
      <Skeleton className="mt-3 h-2.5 w-4/5" />
    </div>
  );
}

/**
 * One supplier beside the list: its score against the tenant minimum, Do not cite with why it
 * is on, spend and invoices, open questions, contacts, contracts, prices and documents.
 */
export function SupplierRecord({ supplierId }: { supplierId: string }): ReactElement {
  const timezone = useTenantTimezone();
  const queryClient = useQueryClient();
  const admin = isAdmin(useRole());
  const query = useQuery(supplierProfileQuery(supplierId));
  const overview = useQuery(supplierOverviewQuery);
  const openReview = useQuery(openReviewQuery);

  const toggle = useMutation({
    mutationFn: async (doNotCite: boolean) => {
      const { data } = await apiClient.PATCH("/suppliers/{supplier_id}", {
        params: { path: { supplier_id: supplierId } },
        body: { do_not_cite: doNotCite },
      });
      if (data === undefined) throw new Error("No supplier returned");
      return data;
    },
    onSuccess: (supplier) => {
      // The switch shows the saved value at once, then the profile and the list catch up.
      queryClient.setQueryData(supplierProfileQuery(supplierId).queryKey, (profile) =>
        profile === undefined ? profile : { ...profile, supplier: { ...profile.supplier, do_not_cite: supplier.do_not_cite } },
      );
      void queryClient.invalidateQueries({ queryKey: ["supplier-profile", supplierId] });
      void queryClient.invalidateQueries({ queryKey: ["suppliers"] });
    },
  });

  if (query.isPending) return <RecordSkeleton />;
  if (query.data === undefined) {
    return (
      <div className="px-[22px] py-[18px]">
        {isNotFoundError(query.error) ? (
          <EmptyState
            title="This supplier is not in your workspace."
            reason="The link may be old, or the supplier was merged into another."
            actions={
              <Link to="/suppliers" className={buttonClass("secondary", "sm")}>
                Back to suppliers
              </Link>
            }
          />
        ) : (
          <ErrorState
            message={`Couldn't load this supplier: ${failureReason(query.error)}.`}
            onRetry={() => void query.refetch()}
          />
        )}
      </div>
    );
  }

  const profile = query.data;
  const { supplier } = profile;
  const row = overview.data?.items.find((candidate) => candidate.id === supplierId);
  const minimum = overview.data?.score_minimum;
  const spend = Object.entries(profile.spend_12m);
  const question = (openReview.data ?? []).find(
    (item) => item.subject_type === "supplier" && item.subject_id === supplierId,
  );

  return (
    <article aria-labelledby="supplier-heading" className="px-[22px] py-[18px] text-xs">
      {query.isError ? (
        <ErrorState
          message={refreshFailed("this supplier", query.error, query.dataUpdatedAt, timezone)}
          onRetry={() => void query.refetch()}
        />
      ) : null}
      <p className="mb-1 hidden text-[11px] text-dim md:block">Suppliers</p>
      <div className="flex items-end justify-between gap-4">
        <div className="min-w-0">
          <h2 id="supplier-heading" className="text-base font-semibold tracking-tight">
            {supplier.name}
          </h2>
          <p className="mt-0.5 text-mut">
            {profile.last_document_at === null
              ? "No documents yet"
              : `Last document ${formatTenantDay(profile.last_document_at, timezone)}${profile.last_document_kind === null ? "" : ` · ${documentKindText(profile.last_document_kind).toLowerCase()}`}`}
          </p>
        </div>
        <div className="shrink-0 text-right">
          <b className={`font-mono text-xl ${row?.below_minimum === true ? "text-bad" : ""}`}>
            {supplier.score === null ? <span className="text-dim">none</span> : formatNumber(supplier.score)}
          </b>
          <p className="text-[11px] text-dim">
            {minimum === undefined ? "score" : `score · your minimum is ${minimum.toString()}`}
          </p>
        </div>
      </div>

      <DoNotCiteToggle
        checked={supplier.do_not_cite}
        canChange={admin}
        busy={toggle.isPending}
        supplierName={supplier.name}
        reason={doNotCiteReason(profile, timezone)}
        failed={toggle.isError}
        onChange={(next) => {
          toggle.mutate(next);
        }}
        onRetry={() => {
          toggle.mutate(!supplier.do_not_cite);
        }}
      />

      <dl className="mt-3.5 grid grid-cols-2 gap-px overflow-hidden rounded-[10px] border border-line bg-line sm:grid-cols-4">
        <Kpi label="Spend, 12 months">
          {spend.length === 0 ? (
            <span className="text-dim">none</span>
          ) : (
            spend.map(([currency, amount]) => (
              <span key={currency} className="block">
                <b className={FIGURE}>{formatMoney(amount)}</b>
                <span className="block text-[10.5px] text-dim">{currency}</span>
              </span>
            ))
          )}
        </Kpi>
        <Kpi label="Invoices, 12 months">
          <b className={FIGURE}>{profile.invoice_count_12m}</b>
        </Kpi>
        <Kpi label="Items bought">
          <b className={FIGURE}>{profile.item_count}</b>
        </Kpi>
        <Kpi label="Open questions">
          <span className="flex items-center gap-2">
            <b className={`${FIGURE} ${profile.open_review_items > 0 ? "text-need" : ""}`}>
              {profile.open_review_items}
            </b>
            {profile.open_review_items > 0 ? (
              <Link
                to="/review"
                search={question === undefined ? { subject_type: "supplier" } : { id: question.id }}
                className={buttonClass("secondary", "sm")}
              >
                Answer
              </Link>
            ) : null}
          </span>
        </Kpi>
      </dl>

      <Section title="Contacts" note="added when they email you">
        {profile.contacts.length === 0 ? (
          <p className="py-2 text-mut">No contacts yet. APRON adds one when this supplier emails you.</p>
        ) : (
          <ul>
            {profile.contacts.map((contact) => (
              <li key={contact.id} className="flex gap-2 border-b border-[#161616] py-[7px] last:border-0">
                <span className={`w-[110px] shrink-0 truncate ${contact.name === null ? "text-dim" : ""}`}>
                  {contact.name ?? "no name"}
                </span>
                <span className="min-w-0 truncate font-mono text-mut">{contact.email}</span>
              </li>
            ))}
          </ul>
        )}
      </Section>

      <Section title="Contracts" note={profile.contracts.length}>
        {profile.contracts.length === 0 ? (
          <p className="py-2 text-mut">
            No contracts yet.{" "}
            <Link to="/contracts" className="text-fg underline underline-offset-2">
              Upload a contract
            </Link>{" "}
            and APRON checks every price and ask against its terms.
          </p>
        ) : (
          <ul>
            {profile.contracts.map((contract) => (
              <ContractRow key={contract.id} contract={contract} />
            ))}
          </ul>
        )}
      </Section>

      <SupplierPrices supplierId={supplierId} supplierName={supplier.name} />
      <SupplierDocuments supplierId={supplierId} supplierName={supplier.name} />
    </article>
  );
}
