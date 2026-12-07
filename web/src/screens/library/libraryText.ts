import { libraryFileUrl, libraryThumbnailUrl } from "../../api/token.ts";
import type { LibrarySort } from "../../api/endpoints.ts";
import type { LibraryItem } from "../../api/schemas.ts";

export const SORTS: readonly LibrarySort[] = ["newest", "oldest", "title", "artist", "size"];

export function itemSubtitle(item: LibraryItem): string {
  if (item.kind === "music") {
    return [item.artist ?? item.album_artist, item.album].filter(Boolean).join(" · ");
  }
  return item.uploader ?? item.artist ?? "";
}

/** Thumbnail URL; a picture without a separate thumbnail is shown as itself. */
export function itemThumbnail(item: LibraryItem): string | null {
  if (item.thumbnail_path) return libraryThumbnailUrl(item.id);
  if (item.kind === "image" && !item.missing) return libraryFileUrl(item.id);
  return null;
}

export const isSquare = (item: LibraryItem): boolean => item.kind === "music";
