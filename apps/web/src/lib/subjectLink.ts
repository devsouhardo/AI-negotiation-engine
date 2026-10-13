import type { LinkOptions } from "@tanstack/react-router";

import type { components } from "@/api/types";

export type SubjectLink = components["schemas"]["SubjectLink"];

/** The one renderer for a review, approval or run subject link (#589). The API
 *  resolves the screen (a message to its negotiation, a pack to its item); the
 *  web never guesses a path from `subject_type`. A subject with no screen falls
 *  back to the list it came from. */
export function subjectHref(
  subject: { subject_link: SubjectLink | null },
  fallback: string,
): string {
  return subject.subject_link?.href ?? fallback;
}

/** The same screen as router `Link` props, so following it navigates in place (#786). */
export function subjectLinkOptions(
  subject: { subject_link: SubjectLink | null },
  fallback: LinkOptions,
): LinkOptions {
  const link = subject.subject_link;
  return link === null ? fallback : { to: link.route, params: link.params, search: link.search };
}
