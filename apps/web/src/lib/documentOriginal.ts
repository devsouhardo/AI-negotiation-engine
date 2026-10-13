import { isApiError } from "@/api/client";
import { apiClient } from "@/lib/apiClient";

const BLOCKED = "The browser blocked the new tab. Allow pop-ups for APRON and try again.";

/**
 * Open a document's stored file in a new tab through the API's five-minute presigned link (#784),
 * at `page` when given: a PDF viewer reads `#page=N`. The tab opens before the request so the
 * browser does not treat it as an unasked popup, and closes again when the link fails. A tab
 * navigation is not bound by the app's CSP connect-src, so the storage origin needs no entry.
 */
export async function openOriginal(documentId: string, page?: number | null): Promise<void> {
  const tab = window.open("", "_blank");
  if (tab === null) throw new Error(BLOCKED);
  try {
    const { data } = await apiClient.GET("/documents/{document_id}/original", {
      params: { path: { document_id: documentId } },
    });
    if (data === undefined) throw new Error("No link returned");
    tab.opener = null;
    tab.location.href = page == null ? data.url : `${data.url}#page=${page.toString()}`;
  } catch (error) {
    tab.close();
    throw error;
  }
}

/** Why the original did not open, in words. */
export function originalFailure(error: unknown): string {
  if (isApiError(error) && error.status === 410) return "The original was removed by your retention setting.";
  if (isApiError(error) && error.status === 404) return "The original file is missing from storage.";
  if (error instanceof Error && error.message === BLOCKED) return BLOCKED;
  return "The original did not open. Try again.";
}
