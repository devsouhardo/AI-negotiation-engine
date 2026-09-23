import type { ReactElement } from "react";

import type { components } from "@/api/types";

type Preview = components["schemas"]["DigestPreviewOut"];

export type DigestFrameProps = {
  preview: Preview;
};

/** The email exactly as the job sends it: header fields as text, the HTML in a
 *  sandboxed frame so its styles and markup never touch the app DOM. The frame
 *  stays cross-origin (no allow-same-origin, no forms, no navigation); scripts
 *  are allowed only because a fully script-less frame cannot be driven by the
 *  e2e suite's frame locators, and the digest HTML carries none anyway. */
export function DigestFrame({ preview }: DigestFrameProps): ReactElement {
  return (
    <div className="border border-line">
      <dl className="grid min-w-0 grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-1 border-b border-line p-3 text-xs">
        <dt className="text-mut">From</dt>
        <dd className="min-w-0 break-all">{preview.from_address}</dd>
        <dt className="text-mut">To</dt>
        <dd className="min-w-0 break-all">{preview.to}</dd>
        <dt className="text-mut">Subject</dt>
        <dd data-testid="digest-subject" className="min-w-0 break-words">
          {preview.subject}
        </dd>
        <dt className="text-mut">Week</dt>
        <dd>{preview.week}</dd>
      </dl>
      <iframe
        title="Weekly digest preview"
        sandbox="allow-scripts"
        srcDoc={preview.html}
        className="block h-[640px] w-full bg-bg"
      />
    </div>
  );
}
