import clsx from "clsx";
import { EighthNotes, File, Film, Image as ImageIcon, AudioLines } from "lucide-react";
import { useState } from "react";
import type { MediaKind } from "../../api/schemas.ts";

const ICONS = { video: Film, music: EighthNotes, audio: AudioLines, image: ImageIcon, file: File } as const;

interface ThumbProps {
  src: string | null | undefined;
  kind: MediaKind | null | undefined;
  className?: string;
  iconClassName?: string;
}

/** Thumbnail with a kind icon fallback (never a broken image). */
export function Thumb({ src, kind, className, iconClassName }: ThumbProps) {
  const [failedSrc, setFailedSrc] = useState<string | null>(null);
  const Icon = ICONS[kind ?? "file"];
  const showImage = Boolean(src) && failedSrc !== src;
  return (
    <div className={clsx("relative overflow-hidden bg-surface-2", className)}>
      {showImage && src ? (
        <img
          src={src}
          alt=""
          loading="lazy"
          decoding="async"
          referrerPolicy="no-referrer"
          onError={() => setFailedSrc(src)}
          className="absolute inset-0 size-full object-cover"
        />
      ) : (
        <div className="absolute inset-0 flex items-center justify-center text-fg-subtle">
          <Icon aria-hidden className={clsx("size-5", iconClassName)} strokeWidth={1.75} />
        </div>
      )}
    </div>
  );
}
