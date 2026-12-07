const META_NAME = "downloady-token";

/** Pairing token: injected by the server as <meta name="downloady-token">. */
export function readToken(doc: Document = document): string | null {
  const metas = doc.querySelectorAll<HTMLMetaElement>(`meta[name="${META_NAME}"]`);
  for (const meta of metas) {
    const value = meta.content.trim();
    if (value) return value;
  }
  const fallback: unknown = import.meta.env.VITE_DOWNLOADY_TOKEN;
  return typeof fallback === "string" && fallback.trim() ? fallback.trim() : null;
}

let cached: string | null | undefined;

export function getToken(): string | null {
  if (cached === undefined) cached = readToken();
  return cached;
}

/** For tests only. */
export function resetTokenCache(): void {
  cached = undefined;
}

/** GET-only URL with the token in the query (media, thumbnails, SSE). */
export function withToken(path: string, params: Record<string, string> = {}): string {
  const search = new URLSearchParams(params);
  const token = getToken();
  if (token) search.set("token", token);
  const query = search.toString();
  return query ? `${path}?${query}` : path;
}

export function libraryFileUrl(id: string, download = false): string {
  return withToken(
    `/api/library/${encodeURIComponent(id)}/file`,
    download ? { download: "1" } : {},
  );
}

export function libraryThumbnailUrl(id: string): string {
  return withToken(`/api/library/${encodeURIComponent(id)}/thumbnail`);
}
