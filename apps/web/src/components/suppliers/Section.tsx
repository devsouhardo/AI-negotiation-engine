import type { ReactElement, ReactNode } from "react";

/** A titled part of a record, e.g. "Contacts · added when they email you". */
export function Section({
  title,
  note,
  children,
}: {
  title: string;
  note?: ReactNode;
  children: ReactNode;
}): ReactElement {
  return (
    <section aria-label={title} className="mt-[18px]">
      <h3 className="flex items-baseline justify-between gap-3 border-b border-line pb-1.5 text-[12.5px] font-semibold">
        {title}
        {note === undefined ? null : <span className="text-[11px] font-normal text-dim">{note}</span>}
      </h3>
      {children}
    </section>
  );
}
