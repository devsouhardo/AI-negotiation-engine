import { sessionToken } from "./apiClient";

// Saves a file the API serves. The API takes a bearer token, which a plain link cannot send,
// so the file is fetched with the session's token and handed to the browser as a blob.
export async function downloadFromApi(
  path: string,
  filename: string,
): Promise<void> {
  const base = (import.meta.env.VITE_API_BASE_URL || "").replace(/\/$/u, "");
  const token = await sessionToken();
  const response = await fetch(`${base}${path}`, {
    headers: token === null ? {} : { Authorization: `Bearer ${token}` },
  });
  if (!response.ok)
    throw new Error(`Download failed with ${String(response.status)}`);
  const url = URL.createObjectURL(await response.blob());
  const link = Object.assign(document.createElement("a"), {
    href: url,
    download: filename,
  });
  link.click();
  setTimeout(() => {
    URL.revokeObjectURL(url);
  }, 0);
}
