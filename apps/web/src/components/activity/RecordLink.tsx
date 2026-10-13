import { Link } from "@tanstack/react-router";
import type { ReactElement, ReactNode } from "react";

import type { SubjectLink } from "@/lib/subjectLink";

/** The API's typed link to a record's screen, followed in place by the router. */
export function RecordLink({
  link,
  className,
  children,
}: {
  link: SubjectLink;
  className?: string;
  children: ReactNode;
}): ReactElement {
  return (
    <Link to={link.route} params={link.params} search={link.search} className={className}>
      {children}
    </Link>
  );
}
