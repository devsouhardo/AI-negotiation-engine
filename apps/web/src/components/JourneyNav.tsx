import { useQuery } from "@tanstack/react-query";
import { Link, useLocation } from "@tanstack/react-router";
import type { ReactElement, ReactNode } from "react";

import { Icon, type IconName } from "@/components/ui/icons";
import { formatMoney } from "@/lib/format";
import {
  documentCountsQuery,
  negotiationsQuery,
  openOpportunitiesCountQuery,
  openReviewQuery,
  pendingApprovalsQuery,
  savingsSummaryQuery,
} from "@/lib/journeyQueries";

type Part = { text: string; tone?: "work" | "need" | "ok" };

const PART_TONE = { work: "text-work", need: "text-need", ok: "text-ok" } as const;

/** Joins a stage's sentence parts with " · ", each colored by what it means. */
function Sentence({ parts }: { parts: readonly Part[] }): ReactElement {
  return (
    <small className="block text-[10.5px] leading-snug text-dim">
      {parts.map((part, index) => (
        <span key={part.text}>
          {index > 0 ? " · " : ""}
          <span className={part.tone === undefined ? "" : PART_TONE[part.tone]}>{part.text}</span>
        </span>
      ))}
    </small>
  );
}

function plural(count: number, one: string, many: string): string {
  return `${count.toString()} ${count === 1 ? one : many}`;
}

/** One live sentence per journey stage, from lists the screens already load (#771). */
function useStageSentences(): Record<string, readonly Part[] | undefined> {
  const documents = useQuery(documentCountsQuery).data;
  const review = useQuery(openReviewQuery).data;
  const opportunities = useQuery(openOpportunitiesCountQuery).data;
  const negotiations = useQuery(negotiationsQuery).data;
  const approvals = useQuery(pendingApprovalsQuery).data;
  const savings = useQuery(savingsSummaryQuery).data;

  const bringIn: Part[] | undefined = documents && [
    ...(documents.total === 0 ? [{ text: "Start here", tone: "work" as const }] : []),
    ...(documents.working > 0 ? [{ text: `${documents.working.toString()} working`, tone: "work" as const }] : []),
    ...(documents.needs_you + documents.held + documents.failed > 0
      ? [{ text: `${(documents.needs_you + documents.held + documents.failed).toString()} need you`, tone: "need" as const }]
      : []),
  ];
  const toAnswer = negotiations?.filter((n) => n.state === "SUPPLIER_RESPONSE" || n.state === "COUNTER").length ?? 0;
  const waiting = negotiations?.filter((n) => n.state === "SENT").length ?? 0;
  const open = negotiations?.filter((n) => n.state !== "CLOSED").length ?? 0;

  return {
    bringIn: bringIn && (bringIn.length > 0 ? bringIn : [{ text: "Up to date" }]),
    check: review && [review.length > 0 ? { text: plural(review.length, "question", "questions"), tone: "need" } : { text: "Nothing to check" }],
    find: opportunities === undefined ? undefined : [opportunities > 0 ? { text: `${opportunities.toString()} ready` } : { text: "None yet" }],
    negotiate:
      negotiations &&
      (toAnswer + waiting + open === 0
        ? [{ text: "None open" }]
        : [
            ...(toAnswer > 0 ? [{ text: `${toAnswer.toString()} to answer`, tone: "need" as const }] : []),
            ...(waiting > 0 ? [{ text: `${waiting.toString()} waiting on suppliers` }] : []),
            ...(toAnswer + waiting === 0 ? [{ text: `${open.toString()} open` }] : []),
          ]),
    approve: approvals && [approvals.length > 0 ? { text: `${approvals.length.toString()} to decide`, tone: "need" } : { text: "Nothing waiting" }],
    prove:
      savings && (savings.realized === null ? [{ text: "Nothing realized yet" }] : [{ text: `${formatMoney(savings.realized, savings.currency)} realized`, tone: "ok" }]),
  };
}

type Stage = { key: string; label: string; icon: IconName; to: string; paths: readonly string[]; sub?: readonly (readonly [string, string])[] };

const STAGES: readonly Stage[] = [
  { key: "bringIn", label: "Bring in", icon: "bringIn", to: "/documents", paths: ["/documents"] },
  { key: "check", label: "Check", icon: "check", to: "/review", paths: ["/review"] },
  { key: "find", label: "Find", icon: "find", to: "/opportunities", paths: ["/opportunities", "/compare"], sub: [["Quote comparison", "/compare"]] },
  { key: "negotiate", label: "Negotiate", icon: "negotiate", to: "/negotiations", paths: ["/negotiations"] },
  { key: "approve", label: "Approve", icon: "approve", to: "/approvals", paths: ["/approvals"] },
  { key: "prove", label: "Prove", icon: "prove", to: "/savings", paths: ["/savings"] },
];

export const RECORDS = [
  ["Suppliers", "/suppliers"],
  ["Items", "/items"],
  ["Contracts", "/contracts"],
] as const;

export const SETTINGS = [
  ["Policy", "/policy"],
  ["Mailboxes", "/setup/mailboxes"],
  ["AI activity", "/activity"],
  ["Weekly digest", "/digest"],
  ["Setup", "/setup"],
] as const;

// Links match exactly; section highlighting (a stage on its nested routes) is decided here.
const EXACT = { exact: true, includeSearch: false } as const;

function isOn(pathname: string, paths: readonly string[]): boolean {
  return paths.some((path) => pathname === path || pathname.startsWith(`${path}/`));
}

function Group({ label, children }: { label: string; children: ReactNode }): ReactElement {
  return (
    <div>
      <p className="mb-1.5 mt-5 px-2 text-[10px] uppercase tracking-wider text-dim">{label}</p>
      {children}
    </div>
  );
}

/**
 * The sidebar is the journey: Home, then the six stages on one path, each with a live
 * sentence, then records and settings. Every page keeps its URL.
 */
export function JourneyNav({ onNavigate }: { onNavigate: () => void }): ReactElement {
  const pathname = useLocation({ select: (location) => location.pathname });
  const sentences = useStageSentences();
  const linkClass = (on: boolean) =>
    `flex items-center gap-2 rounded-md px-2 py-1 text-xs ${on ? "bg-sur2 text-fg" : "text-mut hover:text-fg"}`;

  return (
    <nav aria-label="Primary navigation">
      <Link to="/" activeOptions={EXACT} className={linkClass(pathname === "/")} aria-current={pathname === "/" ? "page" : undefined} onClick={onNavigate}>
        <Icon name="home" />
        Home
      </Link>
      <Group label="Journey">
        <ol className="relative">
          <span aria-hidden="true" className="absolute bottom-5 left-[21px] top-5 w-px bg-line" />
          {STAGES.map((stage) => {
            const on = isOn(pathname, stage.paths);
            const onSub = stage.sub?.some(([, to]) => isOn(pathname, [to])) ?? false;
            const parts = sentences[stage.key];
            return (
              <li key={stage.key}>
                <Link
                  to={stage.to}
                  activeOptions={EXACT}
                  aria-current={on && !onSub ? "page" : undefined}
                  className={`relative flex items-center gap-2.5 rounded-lg px-1.5 py-1.5 ${on ? "bg-sur" : "hover:bg-sur"}`}
                  onClick={onNavigate}
                >
                  <span
                    className={`z-10 grid size-7 shrink-0 place-items-center rounded-full border bg-bg ${on ? "border-fg text-fg" : "border-line text-mut"}`}
                  >
                    <Icon name={stage.icon} className="size-[14px]" />
                  </span>
                  <span className="min-w-0">
                    <span className="block text-xs font-medium text-fg">{stage.label}</span>
                    {parts ? <Sentence parts={parts} /> : <span aria-hidden="true" className="mt-1 block h-2 w-20 rounded bg-sur2" />}
                  </span>
                </Link>
                {stage.sub?.map(([label, to]) => (
                  <Link
                    key={to}
                    to={to}
                    activeOptions={EXACT}
                    aria-current={pathname === to ? "page" : undefined}
                    className={`ml-11 block rounded-md px-2 py-0.5 text-[11px] ${pathname === to ? "text-fg" : "text-dim hover:text-fg"}`}
                    onClick={onNavigate}
                  >
                    {label}
                  </Link>
                ))}
              </li>
            );
          })}
        </ol>
      </Group>
      {(
        [
          ["Records", RECORDS],
          ["Settings", SETTINGS],
        ] as const
      ).map(([label, links]) => (
        <Group key={label} label={label}>
          <div className="grid gap-0.5">
            {links.map(([text, to]) => {
              // Setup covers its Supplier email page; Mailboxes has its own link.
              const on = to === "/setup" ? pathname === to || pathname === "/setup/email" : isOn(pathname, [to]);
              return (
                <Link key={to} to={to} activeOptions={EXACT} aria-current={on ? "page" : undefined} className={linkClass(on)} onClick={onNavigate}>
                  {text}
                </Link>
              );
            })}
          </div>
        </Group>
      ))}
    </nav>
  );
}

/** Below md: the five places a phone needs, with Check's count; More opens the full menu. */
export function PhoneBar({ onMore, moreOpen }: { onMore: () => void; moreOpen: boolean }): ReactElement {
  const pathname = useLocation({ select: (location) => location.pathname });
  const questions = useQuery(openReviewQuery).data?.length ?? 0;
  const items: readonly (readonly [string, string, IconName])[] = [
    ["Home", "/", "home"],
    ["Files", "/documents", "bringIn"],
    ["Check", "/review", "check"],
    ["Deals", "/negotiations", "negotiate"],
  ];
  return (
    <nav aria-label="Phone navigation" className="fixed inset-x-0 bottom-0 z-30 grid grid-cols-5 border-t border-line bg-bg pb-[env(safe-area-inset-bottom)] md:hidden">
      {items.map(([label, to, icon]) => {
        const on = to === "/" ? pathname === "/" : isOn(pathname, [to]);
        return (
          <Link key={to} to={to} activeOptions={EXACT} aria-current={on ? "page" : undefined} className={`flex min-h-12 flex-col items-center justify-center gap-0.5 text-[10px] ${on ? "text-fg" : "text-dim"}`}>
            <Icon name={icon} className="size-4" />
            <span>
              {label}
              {to === "/review" && questions > 0 ? <span className="ml-1 text-need">{questions}</span> : null}
            </span>
          </Link>
        );
      })}
      <button
        type="button"
        aria-expanded={moreOpen}
        aria-controls="app-sidebar"
        className={`flex min-h-12 flex-col items-center justify-center gap-0.5 text-[10px] ${moreOpen ? "text-fg" : "text-dim"}`}
        onClick={onMore}
      >
        <Icon name="settings" className="size-4" />
        More
      </button>
    </nav>
  );
}
