import { Link } from "@tanstack/react-router";
import type { ReactElement } from "react";

import type { components } from "@/api/types";
import { buttonClass } from "@/components/ui/button";
import { EmptyState, Skeleton } from "@/components/ui/states";

type Preview = components["schemas"]["DigestPreviewOut"];

/** "2026-W42" reads "Week 42 of 2026"; anything else is shown as the API sent it. */
export function weekLabel(week: string): string {
  const match = /^(\d{4})-W(\d{2})$/u.exec(week);
  return match === null ? week : `Week ${Number(match[2]).toString()} of ${match[1] ?? ""}`;
}

const FRAME_HEIGHT = "h-[640px]";

export type DigestFrameProps = {
  preview: Preview;
};

/**
 * The email as it arrives: From, To, Subject and the week as text, then the body exactly
 * as the job sends it, in a sandboxed frame so its styles and markup never touch the app
 * DOM. The frame stays cross-origin (no allow-same-origin, no forms, no navigation);
 * scripts are allowed only because a fully script-less frame cannot be driven by the
 * e2e suite's frame locators, and the digest HTML carries none anyway. A digest with
 * nothing in it is never sent, so it reads as "nothing to report yet".
 */
export function DigestFrame({ preview }: DigestFrameProps): ReactElement {
  if (!preview.has_content) {
    return (
      <div className="rounded-[10px] border border-line px-[18px] pb-5">
        <EmptyState
          title="Nothing to report yet."
          reason="Your first digest arrives the Monday after APRON finds a saving or something waits on you."
          actions={
            <Link to="/documents" className={buttonClass("secondary", "sm")}>
              Add documents
            </Link>
          }
        />
      </div>
    );
  }
  return (
    <div className="overflow-hidden rounded-[10px] border border-line">
      <dl className="grid min-w-0 grid-cols-[60px_minmax(0,1fr)] gap-x-2 gap-y-[3px] border-b border-line px-3.5 py-2.5 text-[11.5px] text-mut">
        <dt>From</dt>
        <dd className="min-w-0 break-all font-medium text-fg">
          {preview.from_address ?? (
            <>
              APRON digest <span className="font-normal text-dim">· sender not set up in this deployment</span>
            </>
          )}
        </dd>
        <dt>To</dt>
        <dd className="min-w-0 break-all font-medium text-fg">{preview.to}</dd>
        <dt>Subject</dt>
        <dd data-testid="digest-subject" className="min-w-0 break-words font-medium text-fg">
          {preview.subject}
        </dd>
        <dt>Week</dt>
        <dd className="font-medium text-fg">{weekLabel(preview.week)}</dd>
      </dl>
      <iframe
        title="Weekly digest preview"
        sandbox="allow-scripts"
        srcDoc={preview.html}
        className={`block w-full bg-bg ${FRAME_HEIGHT}`}
      />
    </div>
  );
}

/** The preview's shape while it builds, at the frame's full height so nothing jumps. */
export function DigestFrameSkeleton(): ReactElement {
  return (
    <div role="status" aria-label="Building the preview" className="overflow-hidden rounded-[10px] border border-line">
      <div className="grid gap-2 border-b border-line px-3.5 py-2.5">
        {["w-56", "w-48", "w-72", "w-24"].map((width) => (
          <Skeleton key={width} className={`h-2.5 max-w-full ${width}`} />
        ))}
      </div>
      <div className={FRAME_HEIGHT} />
    </div>
  );
}
