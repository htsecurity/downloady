import { Info, TriangleExclamationPoint } from "lucide-react";
import { useState } from "react";
import type { LibraryItem } from "../../api/schemas.ts";
import { libraryFileUrl } from "../../api/token.ts";
import { Thumb } from "../../components/ui/Thumb.tsx";
import { useI18n } from "../../i18n/useI18n.ts";
import { itemThumbnail } from "./libraryText.ts";

function Notice({ tone, children }: { tone: "warning" | "info"; children: string }) {
  const Icon = tone === "warning" ? TriangleExclamationPoint : Info;
  const colors = tone === "warning" ? "border-warning/30 bg-warning/10 text-warning" : "border-border bg-surface-2 text-fg-muted";
  return (
    <p role="status" className={`flex gap-2 rounded-md border p-3 text-sm ${colors}`}>
      <Icon aria-hidden className="mt-0.5 size-4 shrink-0" strokeWidth={1.75} />
      {children}
    </p>
  );
}

/** Plays a library item in the page. When the browser cannot decode it (for example a
 * Theora video, or picture-less playback), it says so and points to the file actions. */
export function Player({ item }: { item: LibraryItem }) {
  const { t } = useI18n();
  const [unplayable, setUnplayable] = useState(false);
  const src = libraryFileUrl(item.id);
  const notice = unplayable ? <Notice tone="info">{t("detail.unplayable")}</Notice> : null;

  if (item.missing) {
    return <Notice tone="warning">{t("detail.missing")}</Notice>;
  }
  if (item.kind === "video") {
    return (
      <div className="flex flex-col gap-3">
        <video
          controls
          preload="metadata"
          src={src}
          poster={itemThumbnail(item) ?? undefined}
          className="aspect-video w-full rounded-md bg-black"
          onLoadedMetadata={(event) => setUnplayable(event.currentTarget.videoWidth === 0)}
          onError={() => setUnplayable(true)}
        >
          <track kind="captions" />
        </video>
        {notice}
      </div>
    );
  }
  if (item.kind === "music" || item.kind === "audio") {
    return (
      <div className="flex flex-col gap-4">
        <Thumb src={itemThumbnail(item)} kind={item.kind} className="mx-auto aspect-square w-full max-w-72 rounded-lg" iconClassName="size-12" />
        <audio controls preload="metadata" src={src} className="w-full" onError={() => setUnplayable(true)} />
        {notice}
      </div>
    );
  }
  if (item.kind === "image") {
    return <img src={src} alt={item.title} className="max-h-[60vh] w-full rounded-md bg-surface-2 object-contain" />;
  }
  return <p className="rounded-md bg-surface-2 p-4 text-sm text-fg-muted">{t("detail.noPreview")}</p>;
}
