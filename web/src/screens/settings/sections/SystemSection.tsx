import clsx from "clsx";
import { Cpu, TriangleExclamationPoint } from "lucide-react";
import type { UseQueryResult } from "@tanstack/react-query";
import type { SystemInfo, ToolStatus } from "../../../api/schemas.ts";
import { Skeleton } from "../../../components/ui/Skeleton.tsx";
import type { MessageKey } from "../../../i18n/es.ts";
import { apiErrorMessage } from "../../../i18n/messages.ts";
import { useI18n } from "../../../i18n/useI18n.ts";
import { Section } from "../Section.tsx";
import { ffmpegInstallCommand } from "../systemText.ts";

const UPDATE_COMMAND = "uv tool upgrade downloady";


function Command({ label, command }: { label: string; command: string }) {
  return (
    <p className="mt-1 flex flex-wrap items-center gap-2 text-sm text-fg-muted">
      {label}
      <code className="rounded-sm bg-surface-3 px-2 py-0.5 font-mono text-xs text-fg select-all">{command}</code>
    </p>
  );
}

function ToolRow({ label, tool, children }: { label: MessageKey; tool: ToolStatus; children?: React.ReactNode }) {
  const { t } = useI18n();
  return (
    <div className="grid grid-cols-[minmax(0,8rem)_1fr] gap-3 py-3 text-sm sm:grid-cols-[11rem_1fr]">
      <dt className="flex items-center gap-2 text-fg-muted">
        <span aria-hidden className={clsx("size-2 shrink-0 rounded-full", tool.found ? "bg-success" : "bg-danger")} />
        {t(label)}
      </dt>
      <dd className="min-w-0">
        <span className={clsx("tabular font-medium", tool.found ? "text-fg" : "text-danger")}>
          {tool.found ? (tool.version ?? "✓") : t("settings.system.notFound")}
        </span>
        {tool.note && <span className="ml-2 text-fg-muted">{tool.note}</span>}
        {children}
      </dd>
    </div>
  );
}

function PlainRow({ label, value }: { label: MessageKey; value: string }) {
  const { t } = useI18n();
  return (
    <div className="grid grid-cols-[minmax(0,8rem)_1fr] gap-3 py-3 text-sm sm:grid-cols-[11rem_1fr]">
      <dt className="pl-4 text-fg-muted">{t(label)}</dt>
      <dd className="tabular min-w-0 font-medium text-fg [overflow-wrap:anywhere]">{value}</dd>
    </div>
  );
}

function SystemBody({ info }: { info: SystemInfo }) {
  const { t } = useI18n();
  const outdated = Boolean(info.latest_yt_dlp && info.yt_dlp.version && info.latest_yt_dlp !== info.yt_dlp.version);
  const install = ffmpegInstallCommand(info.platform);
  return (
    <>
      {!info.ffmpeg.found && (
        <div role="alert" className="flex gap-3 rounded-md border border-danger/30 bg-danger/10 p-4">
          <TriangleExclamationPoint aria-hidden className="mt-0.5 size-5 shrink-0 text-danger" strokeWidth={1.75} />
          <div>
            <p className="text-sm font-semibold text-fg">{t("settings.system.ffmpegMissing")}</p>
            <Command label={t("settings.system.install")} command={install} />
          </div>
        </div>
      )}
      <dl className="divide-y divide-border">
        <PlainRow label="settings.system.version" value={info.version} />
        <ToolRow label="settings.system.ytdlp" tool={info.yt_dlp}>
          {outdated && info.latest_yt_dlp ? (
            <>
              <span className="ml-2 text-warning">{t("settings.system.latest", { version: info.latest_yt_dlp })}</span>
              <Command label={t("settings.system.update")} command={UPDATE_COMMAND} />
            </>
          ) : (
            info.latest_yt_dlp && <span className="ml-2 text-success">{t("settings.system.upToDate")}</span>
          )}
        </ToolRow>
        <ToolRow label="settings.system.ffmpeg" tool={info.ffmpeg}>
          {!info.ffmpeg.found && <Command label={t("settings.system.install")} command={install} />}
        </ToolRow>
        <ToolRow label="settings.system.ffprobe" tool={info.ffprobe} />
        <ToolRow label="settings.system.js" tool={info.js_runtime} />
        <ToolRow label="settings.system.gallery" tool={info.gallery_dl} />
        <PlainRow label="settings.system.python" value={info.python} />
        <PlainRow label="settings.system.platform" value={info.platform} />
      </dl>
    </>
  );
}

export function SystemSection({ system }: { system: UseQueryResult<SystemInfo> }) {
  const { t } = useI18n();
  return (
    <Section id="system" title={t("settings.system.title")} icon={Cpu}>
      {system.isPending && <Skeleton className="h-64 w-full" />}
      {system.isError && (
        <p role="alert" className="text-sm text-danger">
          {t("settings.system.loadError")} {apiErrorMessage(t, system.error)}
        </p>
      )}
      {system.data && <SystemBody info={system.data} />}
    </Section>
  );
}
