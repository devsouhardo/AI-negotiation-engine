import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import type { ReactElement } from "react";

import type { components } from "@/api/types";
import { buttonClass } from "@/components/ui/button";
import { StatusDot } from "@/components/ui/status";
import { apiClient } from "@/lib/apiClient";
import { formatNumber } from "@/lib/format";
import {
  REVIEW_BLOCKS,
  answeredSentence,
  describeReview,
  type ReviewEvidence,
} from "@/lib/reviewKinds";
import { subjectLinkOptions, type SubjectLink } from "@/lib/subjectLink";
import { formatTenantDateTime, formatTenantDay, useTenantTimezone } from "@/lib/tenantTime";

import { ResolveAction, type ResolvePayload } from "./ResolveAction";

type ReviewItem = components["schemas"]["ReviewItemOut"];
type CanonicalItem = components["schemas"]["CanonicalItemOut"];

const SOURCES = [
  ["supplier", "Supplier text"],
  ["yours", "Your data"],
  ["check", "APRON's check"],
] as const;

const OPEN_LABEL: Record<SubjectLink["route"], string> = {
  "/compare": "Open the comparison",
  "/contracts/$id": "Open the contract",
  "/documents": "Open the document",
  "/documents/$id/map": "Open the file mapping",
  "/items": "Open Items",
  "/items/$id": "Open the item",
  "/negotiations/$id": "Open the negotiation",
  "/opportunities": "Open the opportunity",
  "/review": "Open in Check",
  "/savings": "Open savings",
};

/** Your confirmed packs for a pack question, and who confirmed each, read from the item the pack belongs to. */
function packEvidence(item: ReviewItem, catalog: CanonicalItem, timezone: string | undefined): ReviewEvidence[] {
  const packs = catalog.packs ?? [];
  const confirmed = packs.flatMap((pack) => {
    if (!pack.confirmed || pack.units_per_pack === null || pack.id === item.subject_id) return [];
    const by = pack.confirmed_by_name ?? null;
    const when = pack.confirmed_at === null ? null : formatTenantDay(pack.confirmed_at, timezone);
    const confirmation = [by === null ? null : `by ${by}`, when].filter((part) => part !== null).join(", ");
    return [
      {
        source: "yours" as const,
        label: "Confirmed pack",
        text: `1 ${pack.pack_name} = ${formatNumber(pack.units_per_pack)} ${catalog.base_unit}${confirmation === "" ? "" : `, confirmed ${confirmation}`}`,
      },
    ];
  });
  const asked = packs.find((pack) => pack.id === item.subject_id);
  return [
    ...(confirmed.length > 0 ? confirmed : [{ source: "yours" as const, label: "Confirmed packs", text: "None yet" }]),
    ...(asked === undefined ? [] : [{ source: "yours" as const, label: "Asked about", text: `1 ${asked.pack_name} = not confirmed yet` }]),
  ];
}

export type ReviewDetailProps = {
  item: ReviewItem;
  onResolve: (payload: ResolvePayload) => void;
  disabled: boolean;
  error: string | null;
  /** Ask a dismissed item match again; offered only on one. */
  onReopen: () => void;
  /** Phone only: back from one question to the list. */
  onBack: () => void;
};

/** One question: why APRON stopped, the evidence side by side, the answers and what they change. */
export function ReviewDetail({ item, onResolve, disabled, error, onReopen, onBack }: ReviewDetailProps): ReactElement {
  const described = describeReview(item);
  const timezone = useTenantTimezone();
  const sourceLink = subjectLinkOptions(item, { to: "/review" });
  const link = item.subject_link;
  const catalogId = item.kind === "pack_unresolved" && link?.route === "/items/$id" ? link.params.id : undefined;
  // Same key as the item screen, so the cache and its invalidations are shared.
  const catalog = useQuery({
    queryKey: ["item", catalogId],
    enabled: catalogId !== undefined,
    queryFn: async (): Promise<CanonicalItem> => {
      if (catalogId === undefined) throw new Error("No item to load");
      const { data } = await apiClient.GET("/items/{item_id}", {
        params: { path: { item_id: catalogId } },
      });
      if (data === undefined) throw new Error("The API returned no item");
      return data;
    },
  });
  const evidence = [
    ...described.evidence,
    ...(catalog.data === undefined ? [] : packEvidence(item, catalog.data, timezone)),
  ];
  const answered = answeredSentence(item.resolution);
  const alert =
    error === null ? null : (
      <p role="alert" className="mt-2 text-xs text-bad">
        Not saved: {error}
      </p>
    );
  // An item match is answered right here, so it needs no link away.
  const mapsHere = described.answers.some((answer) => answer.action === "link_item");

  return (
    <article
      aria-labelledby={`review-question-${item.id}`}
      data-testid="review-detail"
      className="animate-fade px-5 py-4"
    >
      <button type="button" className={`${buttonClass("ghost", "sm")} -ml-2.5 mb-2 lg:hidden`} onClick={onBack}>
        Back to questions
      </button>
      <p className="text-[11px] text-dim">
        {[REVIEW_BLOCKS[described.blocks], described.context].filter((part) => part !== null).join(" · ")}
      </p>
      <h2 id={`review-question-${item.id}`} className="mt-1.5 text-[17px] font-semibold leading-snug">
        {described.question}
      </h2>
      <p className="mt-1 max-w-2xl text-xs text-mut">{described.why}</p>

      {evidence.length > 0 ? (
        <div className="mt-4 grid gap-3 sm:grid-cols-2">
          {SOURCES.map(([source, tag]) => {
            const pieces = evidence.filter((piece) => piece.source === source);
            if (pieces.length === 0) return null;
            return (
              <section key={source} aria-label={tag} className="rounded-lg border border-line px-3 py-2.5">
                <h3 className="text-[10.5px] text-dim">{tag}</h3>
                <dl className="mt-1.5 space-y-1.5">
                  {pieces.map((piece) => (
                    <div key={`${piece.label}:${piece.text}`}>
                      <dt className="text-[10.5px] text-dim">{piece.label}</dt>
                      <dd
                        className={
                          source === "supplier"
                            ? "mt-0.5 border-l-2 border-[#444] bg-sur px-2 py-1.5 font-mono text-[11.5px] text-[#ddd]"
                            : "text-xs"
                        }
                      >
                        {piece.text}
                      </dd>
                    </div>
                  ))}
                </dl>
              </section>
            );
          })}
        </div>
      ) : null}

      {link !== null && !mapsHere ? (
        <Link className="mt-3 inline-block text-xs text-mut underline hover:text-fg" {...sourceLink}>
          {OPEN_LABEL[link.route]}
        </Link>
      ) : null}

      {item.status === "open" ? (
        <>
          <div className="mt-4">
            <ResolveAction item={item} onResolve={onResolve} disabled={disabled} />
          </div>
          {alert}
          <p className="mt-4 max-w-2xl rounded-lg border border-dashed border-[#2f2f2f] px-3 py-2.5 text-xs text-mut">
            After you answer: {described.after} Your answer is written to the audit log with your name.
          </p>
        </>
      ) : (
        <p className="mt-4 text-xs">
          <StatusDot tone={item.status === "dismissed" ? "idle" : "ok"}>
            {item.status === "dismissed" ? "Dismissed" : "Answered"}
          </StatusDot>{" "}
          <span className="text-mut">
            {[answered, item.resolved_at === null ? null : formatTenantDateTime(item.resolved_at, timezone)]
              .filter((part) => part !== null)
              .join(" · ")}
          </span>
        </p>
      )}
      {item.status === "dismissed" && item.kind === "item_match" ? (
        <div className="mt-3 flex flex-wrap items-center gap-2 text-xs text-mut">
          <button type="button" className={buttonClass("secondary", "sm")} disabled={disabled} onClick={onReopen}>
            Ask again
          </button>
          Its supplier line is still not matched, so none of its prices are compared.
        </div>
      ) : null}
      {item.status === "open" ? null : alert}
    </article>
  );
}
