import { Captions, CircleCheck, CircleX, Cookie, EighthNotes, Folder, Gauge, Languages, Sparkles } from "lucide-react";
import {
  ALLOWED_HEIGHTS,
  COOKIE_BROWSERS,
  LANGUAGES,
  MUSIC_FORMATS,
  PRESETS,
  SPONSORBLOCK_MODES,
  VIDEO_CONTAINERS,
  type Settings,
  type SystemInfo,
} from "../../../api/schemas.ts";
import { Field, Select, TextInput } from "../../../components/ui/Field.tsx";
import { Switch } from "../../../components/ui/Switch.tsx";
import { presetKey } from "../../../i18n/messages.ts";
import { useI18n } from "../../../i18n/useI18n.ts";
import type { DraftErrors, UpdateDraft } from "../draft.ts";
import { Section } from "../Section.tsx";

interface SectionProps {
  draft: Settings;
  update: UpdateDraft;
}

const BROWSER_NAMES: Record<(typeof COOKIE_BROWSERS)[number], string> = {
  none: "",
  chrome: "Chrome",
  firefox: "Firefox",
  safari: "Safari",
  edge: "Edge",
  brave: "Brave",
  chromium: "Chromium",
  opera: "Opera",
  vivaldi: "Vivaldi",
};

export function FolderSection({ draft, update, system, error }: SectionProps & { system: SystemInfo | undefined; error?: string }) {
  const { t } = useI18n();
  const sameAsServer = system && system.download_dir === draft.download_dir;
  return (
    <Section id="folder" title={t("settings.folder.title")} icon={Folder}>
      <Field id="download-dir" label={t("settings.folder.label")} hint={t("settings.folder.hint")} error={error ?? null}>
        <TextInput
          id="download-dir"
          value={draft.download_dir}
          spellCheck={false}
          aria-invalid={Boolean(error)}
          onChange={(event) => update({ download_dir: event.target.value })}
          className="font-mono"
        />
      </Field>
      {sameAsServer && (
        <p className={system.download_dir_writable ? "flex items-center gap-2 text-sm text-success" : "flex items-center gap-2 text-sm text-danger"}>
          {system.download_dir_writable ? (
            <CircleCheck aria-hidden className="size-4" strokeWidth={1.75} />
          ) : (
            <CircleX aria-hidden className="size-4" strokeWidth={1.75} />
          )}
          {system.download_dir_writable ? t("settings.folder.writable") : t("settings.folder.notWritable")}
        </p>
      )}
    </Section>
  );
}

export function QualitySection({ draft, update }: SectionProps) {
  const { t } = useI18n();
  return (
    <Section id="quality" title={t("settings.quality.title")} icon={Sparkles}>
      <div className="grid gap-5 sm:grid-cols-2">
        <Field id="default-preset" label={t("settings.quality.preset")}>
          <Select
            id="default-preset"
            value={draft.default_preset}
            onChange={(event) => update({ default_preset: PRESETS.find((p) => p === event.target.value) ?? "auto" })}
          >
            {PRESETS.map((preset) => (
              <option key={preset} value={preset}>
                {t(presetKey(preset))}
              </option>
            ))}
          </Select>
        </Field>
        <Field id="max-height" label={t("settings.quality.maxHeight")}>
          <Select
            id="max-height"
            value={draft.max_height ?? ""}
            onChange={(event) => update({ max_height: ALLOWED_HEIGHTS.find((h) => String(h) === event.target.value) ?? null })}
          >
            <option value="">{t("download.maxHeightBest")}</option>
            {ALLOWED_HEIGHTS.map((height) => (
              <option key={height} value={height}>
                {height}p
              </option>
            ))}
          </Select>
        </Field>
        <Field id="container" label={t("settings.quality.container")}>
          <Select
            id="container"
            value={draft.video_container}
            onChange={(event) => update({ video_container: VIDEO_CONTAINERS.find((c) => c === event.target.value) ?? "auto" })}
          >
            {VIDEO_CONTAINERS.map((container) => (
              <option key={container} value={container}>
                {t(`settings.quality.container.${container}`)}
              </option>
            ))}
          </Select>
        </Field>
        <Field id="music-format" label={t("settings.quality.musicFormat")}>
          <Select
            id="music-format"
            value={draft.music_format}
            onChange={(event) => update({ music_format: MUSIC_FORMATS.find((f) => f === event.target.value) ?? "original" })}
          >
            {MUSIC_FORMATS.map((format) => (
              <option key={format} value={format}>
                {t(`settings.quality.musicFormat.${format}`)}
              </option>
            ))}
          </Select>
        </Field>
      </div>
    </Section>
  );
}

export function MusicSection({ draft, update }: SectionProps) {
  const { t } = useI18n();
  return (
    <Section id="music" title={t("settings.music.title")} icon={EighthNotes}>
      <Switch id="lyrics" checked={draft.lyrics} onChange={(lyrics) => update({ lyrics })} label={t("settings.music.lyrics")} hint={t("settings.music.lyricsHint")} />
      <Switch id="m3u" checked={draft.playlist_m3u} onChange={(value) => update({ playlist_m3u: value })} label={t("settings.music.m3u")} hint={t("settings.music.m3uHint")} />
      <Switch id="skip" checked={draft.skip_existing} onChange={(value) => update({ skip_existing: value })} label={t("settings.music.skip")} hint={t("settings.music.skipHint")} />
    </Section>
  );
}

interface ExtrasProps extends SectionProps {
  langsText: string;
  onLangs: (text: string) => void;
  errors: DraftErrors;
}

export function ExtrasSection({ draft, update, langsText, onLangs, errors }: ExtrasProps) {
  const { t } = useI18n();
  return (
    <Section id="extras" title={t("settings.extras.title")} icon={Captions}>
      <Switch id="subtitles" checked={draft.subtitles} onChange={(subtitles) => update({ subtitles })} label={t("settings.extras.subtitles")} hint={t("settings.extras.subtitlesHint")} />
      <Field id="langs" label={t("settings.extras.langs")} hint={t("settings.extras.langsHint")} error={errors.subtitle_langs ? t(errors.subtitle_langs) : null}>
        <TextInput id="langs" value={langsText} spellCheck={false} aria-invalid={Boolean(errors.subtitle_langs)} onChange={(event) => onLangs(event.target.value)} />
      </Field>
      <Field id="sponsorblock" label={t("settings.extras.sponsorblock")} hint={t("settings.extras.sponsorblockHint")}>
        <Select
          id="sponsorblock"
          value={draft.sponsorblock}
          onChange={(event) => update({ sponsorblock: SPONSORBLOCK_MODES.find((m) => m === event.target.value) ?? "off" })}
        >
          {SPONSORBLOCK_MODES.map((mode) => (
            <option key={mode} value={mode}>
              {t(`sponsorblock.${mode}`)}
            </option>
          ))}
        </Select>
      </Field>
    </Section>
  );
}

export function CookiesSection({ draft, update }: SectionProps) {
  const { t } = useI18n();
  return (
    <Section id="cookies" title={t("settings.cookies.title")} icon={Cookie}>
      <p className="text-sm text-fg-muted">{t("settings.cookies.explain")}</p>
      <Field id="cookies" label={t("settings.cookies.label")} hint={draft.cookies_from_browser === "safari" ? t("settings.cookies.safariNote") : undefined}>
        <Select
          id="cookies"
          value={draft.cookies_from_browser}
          onChange={(event) => update({ cookies_from_browser: COOKIE_BROWSERS.find((b) => b === event.target.value) ?? "none" })}
        >
          {COOKIE_BROWSERS.map((browser) => (
            <option key={browser} value={browser}>
              {browser === "none" ? t("settings.cookies.none") : BROWSER_NAMES[browser]}
            </option>
          ))}
        </Select>
      </Field>
      <Field id="cookies-file" label={t("settings.cookies.fileLabel")} hint={t("settings.cookies.fileHint")}>
        <TextInput
          id="cookies-file"
          value={draft.cookies_file ?? ""}
          spellCheck={false}
          autoComplete="off"
          placeholder={t("settings.cookies.filePlaceholder")}
          onChange={(event) => update({ cookies_file: event.target.value.trim() === "" ? null : event.target.value })}
          className="font-mono"
        />
      </Field>
    </Section>
  );
}

export function PerformanceSection({ draft, update }: SectionProps) {
  const { t } = useI18n();
  return (
    <Section id="performance" title={t("settings.perf.title")} icon={Gauge}>
      <Field id="concurrency" label={t("settings.perf.concurrency")} hint={t("settings.perf.concurrencyHint")}>
        <div className="flex items-center gap-4">
          <input
            id="concurrency"
            type="range"
            min={1}
            max={8}
            step={1}
            value={draft.concurrency}
            onChange={(event) => update({ concurrency: Number(event.target.value) })}
            className="h-11 flex-1 accent-primary"
          />
          <output htmlFor="concurrency" className="tabular w-8 text-center font-display text-xl font-semibold text-fg">
            {draft.concurrency}
          </output>
        </div>
      </Field>
    </Section>
  );
}

export function LanguageSection({ draft, update }: SectionProps) {
  const { t } = useI18n();
  return (
    <Section id="language" title={t("settings.lang.title")} icon={Languages}>
      <Field id="language-select" label={t("settings.lang.label")}>
        <Select
          id="language-select"
          value={draft.language}
          onChange={(event) => update({ language: LANGUAGES.find((l) => l === event.target.value) ?? "auto" })}
        >
          {LANGUAGES.map((lang) => (
            <option key={lang} value={lang}>
              {t(`settings.lang.${lang}`)}
            </option>
          ))}
        </Select>
      </Field>
    </Section>
  );
}
