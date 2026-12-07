import { FolderTree } from "lucide-react";
import type { PathTemplates, Settings } from "../../../api/schemas.ts";
import { Field, TextInput } from "../../../components/ui/Field.tsx";
import type { MessageKey } from "../../../i18n/es.ts";
import { useI18n } from "../../../i18n/useI18n.ts";
import { renderTemplate, TEMPLATE_FIELDS, type TemplateFields } from "../../../lib/templates.ts";
import type { DraftErrors, UpdateDraft } from "../draft.ts";
import { Section } from "../Section.tsx";

type TemplateKey = keyof PathTemplates;

/** Synthetic sample metadata for the live example (freely licensed / made up). */
const SAMPLES: Record<TemplateKey, { fields: TemplateFields; ext: string }> = {
  video: { fields: { title: "Big Buck Bunny", id: "aqz-KE-bpKQ", platform: "youtube", uploader: "Blender" }, ext: ".mp4" },
  music: {
    fields: { title: "Lumen Drift", artist: "Aurora Static", album: "Night Signals", track_number: 7, year: 2024, platform: "spotify" },
    ext: ".opus",
  },
  audio: { fields: { title: "Episode 12 - Open Formats", id: "ep12", platform: "soundcloud", uploader: "Sample Podcast" }, ext: ".m4a" },
  image: { fields: { platform: "reddit", uploader: "sample_user" }, ext: "/" },
  file: { fields: {}, ext: "/" },
};

const ORDER: readonly TemplateKey[] = ["video", "music", "audio", "image", "file"];

function joinPath(root: string, relative: string): string {
  const separator = root.includes("\\") && !root.includes("/") ? "\\" : "/";
  const base = root.replace(/[\\/]+$/, "");
  return `${base}${separator}${relative.split("/").join(separator)}`;
}

interface Props {
  draft: Settings;
  update: UpdateDraft;
  errors: DraftErrors;
}

export function OrganizationSection({ draft, update, errors }: Props) {
  const { t } = useI18n();
  return (
    <Section id="organization" title={t("settings.org.title")} icon={FolderTree}>
      <div className="flex flex-col gap-2">
        <p className="text-sm text-fg-muted">{t("settings.org.intro")}</p>
        <ul className="flex flex-wrap gap-1.5">
          {TEMPLATE_FIELDS.map((field) => (
            <li key={field}>
              <code className="rounded-sm bg-surface-2 px-1.5 py-0.5 font-mono text-xs text-fg-muted">{`{${field}}`}</code>
            </li>
          ))}
        </ul>
      </div>
      {ORDER.map((key) => {
        const sample = SAMPLES[key];
        const rendered = renderTemplate(draft.templates[key], sample.fields);
        const error = errors.templates[key];
        const label: MessageKey = `settings.org.kind.${key}`;
        return (
          <Field
            key={key}
            id={`template-${key}`}
            label={t(label)}
            error={error ? t(error) : null}
            hint={
              rendered && (
                <span className="flex min-w-0 flex-col gap-0.5 sm:flex-row sm:gap-2">
                  <span className="shrink-0">{t("settings.org.example")}:</span>
                  <code className="font-mono text-xs leading-5 text-fg [overflow-wrap:anywhere]">
                    {joinPath(draft.download_dir || "~/Downloads/Downloady", rendered)}
                    {sample.ext === "/" ? "/" : sample.ext}
                  </code>
                </span>
              )
            }
          >
            <TextInput
              id={`template-${key}`}
              value={draft.templates[key]}
              spellCheck={false}
              aria-invalid={Boolean(error)}
              onChange={(event) => update({ templates: { ...draft.templates, [key]: event.target.value } })}
              className="font-mono"
            />
          </Field>
        );
      })}
    </Section>
  );
}
