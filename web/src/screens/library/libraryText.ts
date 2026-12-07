import { libraryThumbnailUrl } from "../../api/token.ts";
import type { LibrarySort } from "../../api/endpoints.ts";
import type { LibraryItem } from "../../api/schemas.ts";

export const SORTS: readonly LibrarySort[] = ["newest", "oldest", "title", "artist", "size"];

export function itemSubtitle(item: LibraryItem): string {
  if (item.kind === "music") {
    return [item.artist ?? item.album_artist, item.album].filter(Boolean).join(" · ");
  }
  return item.uploader ?? item.artist ?? "";
}

export function itemThumbnail(item: LibraryItem): string | null {
  return item.thumbnail_path ? libraryThumbnailUrl(item.id) : null;
}

export const isSquare = (item: LibraryItem): boolean => item.kind === "music";
