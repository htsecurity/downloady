import clsx from "clsx";
import { useState } from "react";
import { useSaveSettings, useSettings, useSystem } from "../../api/queries.ts";
import type { Settings } from "../../api/schemas.ts";
import { useToast } from "../../components/toast/useToast.ts";
import { Button } from "../../components/ui/Button.tsx";
import { Skeleton } from "../../components/ui/Skeleton.tsx";
import { apiErrorMessage } from "../../i18n/messages.ts";
import { useI18n } from "../../i18n/useI18n.ts";
import { applyPatch, hasErrors, parseLangs, sameSettings, validateDraft, type SettingsPatch } from "./draft.ts";
import { ExtensionSection } from "./sections/ExtensionSection.tsx";
import {
  CookiesSection,
  ExtrasSection,
  FolderSection,
  LanguageSection,
  MusicSection,
  PerformanceSection,
  QualitySection,
} from "./sections/GeneralSections.tsx";
import { OrganizationSection } from "./sections/OrganizationSection.tsx";
import { SystemSection } from "./sections/SystemSection.tsx";

const SECTION_LINKS = [
  ["folder", "settings.folder.title"],
  ["quality", "settings.quality.title"],
  ["music", "settings.music.title"],
  ["extras", "settings.extras.title"],
  ["cookies", "settings.cookies.title"],
  ["organization", "settings.org.title"],
  ["performance", "settings.perf.title"],
  ["language", "settings.lang.title"],
  ["extension", "settings.ext.title"],
  ["system", "settings.system.title"],
] as const;

function SaveBar({ onSave, onDiscard, saving, invalid }: { onSave: () => void; onDiscard: () => void; saving: boolean; invalid: boolean }) {
  const { t } = useI18n();
  return (
    <div className="sticky bottom-[calc(68px+env(safe-area-inset-bottom))] z-20 motion-safe:animate-enter lg:bottom-6">
      <div className="flex flex-col gap-3 rounded-lg border border-border-strong bg-surface-2 p-3 shadow-xl shadow-black/50 sm:flex-row sm:items-center sm:pl-5">
        <p className={clsx("flex-1 text-sm font-medium", invalid ? "text-danger" : "text-fg")} role="status">
          {invalid ? t("settings.invalid") : t("settings.saveBar")}
        </p>
        <div className="flex gap-2">
          <Button variant="ghost" onClick={onDiscard} disabled={saving} className="flex-1 sm:flex-none">
            {t("settings.discard")}
          </Button>
          <Button variant="primary" onClick={onSave} loading={saving} disabled={invalid} className="flex-1 sm:flex-none">
            {saving ? t("settings.saving") : t("settings.save")}
          </Button>
        </div>
      </div>
    </div>
  );
}

function SettingsForm({ server }: { server: Settings }) {
  const { t } = useI18n();
  const toast = useToast();
  const system = useSystem();
  const save = useSaveSettings();
  const [patch, setPatch] = useState<SettingsPatch>({});
  const [langsText, setLangsText] = useState<string | null>(null);
  const draft = applyPatch(server, patch);
  const errors = validateDraft(draft, langsText);
  const dirty = !sameSettings(draft, server) || (langsText !== null && langsText !== server.subtitle_langs.join(", ") && parseLangs(langsText) === null);
  const update = (next: SettingsPatch) => setPatch((current) => ({ ...current, ...next }));

  const onLangs = (text: string) => {
    setLangsText(text);
    const langs = parseLangs(text);
    if (langs) update({ subtitle_langs: langs });
  };
  const discard = () => {
    setPatch({});
    setLangsText(null);
  };
  const onSave = () =>
    save.mutate(draft, {
      onSuccess: () => {
        discard();
        toast({ message: t("settings.saved") });
      },
      onError: (error) => toast({ tone: "error", message: apiErrorMessage(t, error), description: error.message }),
    });

  return (
    <div className="flex flex-col gap-5">
      <FolderSection draft={draft} update={update} system={system.data} {...(errors.download_dir ? { error: t(errors.download_dir) } : {})} />
      <QualitySection draft={draft} update={update} />
      <MusicSection draft={draft} update={update} />
      <ExtrasSection draft={draft} update={update} langsText={langsText ?? draft.subtitle_langs.join(", ")} onLangs={onLangs} errors={errors} />
      <CookiesSection draft={draft} update={update} />
      <OrganizationSection draft={draft} update={update} errors={errors} />
      <PerformanceSection draft={draft} update={update} />
      <LanguageSection draft={draft} update={update} />
      <ExtensionSection />
      <SystemSection system={system} />
      {dirty && <SaveBar onSave={onSave} onDiscard={discard} saving={save.isPending} invalid={hasErrors(errors)} />}
    </div>
  );
}

export function SettingsScreen() {
  const { t } = useI18n();
  const settings = useSettings();
  return (
    <div className="flex flex-col gap-6">
      <header>
        <h1 className="font-display text-2xl font-bold sm:text-[32px]">{t("settings.title")}</h1>
        <p className="mt-1 text-fg-muted">{t("settings.subtitle")}</p>
      </header>
      <div className="grid gap-8 xl:grid-cols-[180px_1fr]">
        <nav aria-label={t("settings.sections")} className="hidden xl:block">
          <ul className="sticky top-10 flex flex-col gap-0.5">
            {SECTION_LINKS.map(([id, label]) => (
              <li key={id}>
                <a href={`#${id}`} className="block rounded-md px-3 py-1.5 text-sm text-fg-muted hover:bg-surface-2 hover:text-fg">
                  {t(label)}
                </a>
              </li>
            ))}
          </ul>
        </nav>
        <div className="min-w-0">
          {settings.isPending && (
            <div className="flex flex-col gap-5">
              {Array.from({ length: 4 }, (_, i) => (
                <Skeleton key={i} className="h-48 w-full" />
              ))}
            </div>
          )}
          {settings.isError && (
            <p role="alert" className="text-danger">
              {t("settings.loadError")} {apiErrorMessage(t, settings.error)}
            </p>
          )}
          {settings.data && <SettingsForm server={settings.data} />}
        </div>
      </div>
    </div>
  );
}
