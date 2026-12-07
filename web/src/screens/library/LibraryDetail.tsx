import { Download, ExternalLink, FolderOpen, Trash, TriangleExclamationPoint, X } from "lucide-react";
import { useState, type ReactNode } from "react";
import { useLibraryItem, useReveal, useSystem } from "../../api/queries.ts";
import type { LibraryItem } from "../../api/schemas.ts";
import { libraryFileUrl } from "../../api/token.ts";
import { useToast } from "../../components/toast/useToast.ts";
import { KindBadge, PlatformChip } from "../../components/ui/Badges.tsx";
import { Button } from "../../components/ui/Button.tsx";
import { IconButton } from "../../components/ui/IconButton.tsx";
import { Modal } from "../../components/ui/Modal.tsx";
import { Skeleton } from "../../components/ui/Skeleton.tsx";
import { Thumb } from "../../components/ui/Thumb.tsx";
import type { MessageKey } from "../../i18n/es.ts";
import { apiErrorMessage, kindKey, platformLabel } from "../../i18n/messages.ts";
import { useI18n } from "../../i18n/useI18n.ts";
import { formatBytes, formatDateTime, formatDuration } from "../../lib/format.ts";
import { DeleteDialog } from "./DeleteDialog.tsx";
import { itemThumbnail } from "./libraryText.ts";

function Player({ item }: { item: LibraryItem }) {
  const { t } = useI18n();
  const src = libraryFileUrl(item.id);
  if (item.missing) {
    return (
      <p className="flex gap-2 rounded-md border border-warning/30 bg-warning/10 p-3 text-sm text-warning">
        <TriangleExclamationPoint aria-hidden className="mt-0.5 size-4 shrink-0" strokeWidth={1.75} />
        {t("detail.missing")}
      </p>
    );
  }
  if (item.kind === "video") {
    return (
      <video controls preload="metadata" src={src} poster={itemThumbnail(item) ?? undefined} className="aspect-video w-full rounded-md bg-black">
        <track kind="captions" />
      </video>
    );
  }
  if (item.kind === "music" || item.kind === "audio") {
    return (
      <div className="flex flex-col gap-4">
        <Thumb src={itemThumbnail(item)} kind={item.kind} className="mx-auto aspect-square w-full max-w-72 rounded-lg" iconClassName="size-12" />
        <audio controls preload="metadata" src={src} className="w-full" />
      </div>
    );
  }
  if (item.kind === "image") {
    return <img src={src} alt={item.title} className="max-h-[60vh] w-full rounded-md bg-surface-2 object-contain" />;
  }
  return <p className="rounded-md bg-surface-2 p-4 text-sm text-fg-muted">{t("detail.noPreview")}</p>;
}

function Row({ label, children }: { label: MessageKey; children: ReactNode }) {
  const { t } = useI18n();
  if (children === null || children === undefined || children === "") return null;
  return (
    <div className="grid grid-cols-[minmax(0,7.5rem)_1fr] gap-3 py-2.5 text-sm sm:grid-cols-[9rem_1fr]">
      <dt className="text-fg-muted">{t(label)}</dt>
      <dd className="min-w-0 text-fg [overflow-wrap:anywhere]">{children}</dd>
    </div>
  );
}

function ExternalUrl({ href }: { href: string }) {
  return (
    <a href={href} target="_blank" rel="noreferrer noopener" className="inline-flex items-start gap-1 text-accent hover:underline">
      <span className="[overflow-wrap:anywhere]">{href}</span>
      <ExternalLink aria-hidden className="mt-0.5 size-3.5 shrink-0" strokeWidth={1.75} />
    </a>
  );
}

function Metadata({ item }: { item: LibraryItem }) {
  const { t, locale } = useI18n();
  const codecs = [item.vcodec, item.acodec].filter((codec) => codec && codec !== "none").join(" + ");
  const track = item.track_number != null ? String(item.track_number) : null;
  return (
    <dl className="divide-y divide-border">
      <Row label="detail.field.platform">{platformLabel(t, item.platform)}</Row>
      <Row label="detail.field.kind">{t(kindKey(item.kind))}</Row>
      <Row label="detail.field.artist">{item.artist}</Row>
      <Row label="detail.field.album">{item.album}</Row>
      <Row label="detail.field.track">{track}</Row>
      <Row label="detail.field.year">{item.release_year}</Row>
      <Row label="detail.field.uploader">{item.kind === "music" ? null : item.uploader}</Row>
      <Row label="detail.field.duration">{formatDuration(item.duration)}</Row>
      <Row label="detail.field.resolution">{item.width && item.height ? `${item.width} × ${item.height}` : null}</Row>
      <Row label="detail.field.codecs">{codecs}</Row>
      <Row label="detail.field.size">{formatBytes(item.file_size, locale)}</Row>
      <Row label="detail.field.format">{item.ext.toUpperCase()}</Row>
      <Row label="detail.field.source">
        <ExternalUrl href={item.source_url} />
      </Row>
      <Row label="detail.field.matched">{item.matched_url ? <ExternalUrl href={item.matched_url} /> : null}</Row>
      <Row label="detail.field.added">{formatDateTime(item.created_at, locale)}</Row>
      <Row label="detail.field.path">
        <code className="font-mono text-xs text-fg-muted">{item.file_path}</code>
      </Row>
    </dl>
  );
}

function Actions({ item, onDelete }: { item: LibraryItem; onDelete: () => void }) {
  const { t } = useI18n();
  const toast = useToast();
  const system = useSystem();
  const reveal = useReveal();
  const canReveal = system.data?.can_reveal ?? true;
  const onReveal = () =>
    reveal.mutate(item.id, {
      onSuccess: () => toast({ tone: "info", message: t("detail.revealed") }),
      onError: (error) => toast({ tone: "error", message: apiErrorMessage(t, error) }),
    });
  return (
    <div className="flex flex-wrap gap-2">
      {!item.missing && (
        <a
          href={libraryFileUrl(item.id, true)}
          download
          className="inline-flex min-h-11 items-center gap-2 rounded-md bg-primary px-4 text-sm font-semibold text-on-primary hover:bg-primary-hover lg:min-h-10"
        >
          <Download aria-hidden className="size-4" strokeWidth={2} />
          {t("detail.download")}
        </a>
      )}
      {canReveal && !item.missing && (
        <Button onClick={onReveal} loading={reveal.isPending} icon={<FolderOpen aria-hidden className="size-4" strokeWidth={1.75} />}>
          {t("detail.reveal")}
        </Button>
      )}
      <Button variant="dangerGhost" onClick={onDelete} icon={<Trash aria-hidden className="size-4" strokeWidth={1.75} />}>
        {t("detail.delete")}
      </Button>
    </div>
  );
}

interface LibraryDetailProps {
  itemId: string | null;
  onClose: () => void;
}

export function LibraryDetail({ itemId, onClose }: LibraryDetailProps) {
  const { t } = useI18n();
  const query = useLibraryItem(itemId);
  const [confirming, setConfirming] = useState(false);
  const item = query.data;
  return (
    <>
    <Modal open={itemId !== null} onClose={onClose} labelledBy="detail-title" variant="drawer">
      <div className="sticky top-0 z-10 flex items-center justify-between gap-3 border-b border-border bg-surface/95 px-5 py-3 backdrop-blur">
        <h2 id="detail-title" className="label-caps text-fg-muted">
          {t("detail.title")}
        </h2>
        <IconButton label={t("detail.close")} onClick={onClose}>
          <X aria-hidden className="size-5" strokeWidth={1.75} />
        </IconButton>
      </div>
      <div className="flex flex-col gap-5 p-5 pb-[calc(20px+env(safe-area-inset-bottom))]">
        {query.isPending && (
          <>
            <Skeleton className="aspect-video w-full" />
            <Skeleton className="h-6 w-3/4" />
            <Skeleton className="h-40 w-full" />
          </>
        )}
        {query.isError && <p role="alert" className="text-danger">{t("detail.loadError")} {apiErrorMessage(t, query.error)}</p>}
        {item && (
          <>
            <Player item={item} />
            <div className="flex flex-col gap-2">
              <div className="flex flex-wrap items-center gap-1.5">
                <KindBadge kind={item.kind} />
                <PlatformChip platform={item.platform} />
              </div>
              <p className="font-display text-xl leading-snug font-semibold text-fg [overflow-wrap:anywhere]">{item.title}</p>
            </div>
            <Actions item={item} onDelete={() => setConfirming(true)} />
            <Metadata item={item} />
          </>
        )}
      </div>
    </Modal>
    {item && (
      <DeleteDialog
        item={item}
        open={confirming}
        onClose={() => setConfirming(false)}
        onDeleted={() => {
          setConfirming(false);
          onClose();
        }}
      />
    )}
    </>
  );
}
