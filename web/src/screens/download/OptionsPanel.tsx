import clsx from "clsx";
import { ChevronDown, SlidersHorizontal } from "lucide-react";
import { useId, useState } from "react";
import { ALLOWED_HEIGHTS, SPONSORBLOCK_MODES, type JobOptions } from "../../api/schemas.ts";
import { Field, Select } from "../../components/ui/Field.tsx";
import { useI18n } from "../../i18n/useI18n.ts";

interface OptionsPanelProps {
  value: JobOptions;
  onChange: (value: JobOptions) => void;
}

const DEFAULT = "";

export function OptionsPanel({ value, onChange }: OptionsPanelProps) {
  const { t } = useI18n();
  const [open, setOpen] = useState(false);
  const panelId = useId();
  const set = (patch: Partial<JobOptions>) => onChange({ ...value, ...patch });

  return (
    <div className="rounded-lg border border-border bg-surface">
      <button
        type="button"
        aria-expanded={open}
        aria-controls={panelId}
        onClick={() => setOpen((current) => !current)}
        className="flex min-h-11 w-full items-center gap-2 rounded-lg px-4 text-sm font-medium text-fg-muted hover:text-fg"
      >
        <SlidersHorizontal aria-hidden className="size-4" strokeWidth={1.75} />
        <span className="flex-1 text-left">{t("download.options")}</span>
        <ChevronDown aria-hidden className={clsx("size-4 transition-transform duration-200", open && "rotate-180")} strokeWidth={1.75} />
      </button>
      {open && (
        <div id={panelId} className="grid gap-4 border-t border-border px-4 pt-4 pb-5 sm:grid-cols-3">
          <Field id="opt-height" label={t("download.maxHeight")}>
            <Select
              id="opt-height"
              value={value.max_height == null ? DEFAULT : String(value.max_height)}
              onChange={(event) => {
                const height = ALLOWED_HEIGHTS.find((h) => String(h) === event.target.value) ?? null;
                set({ max_height: height });
              }}
            >
              <option value={DEFAULT}>{t("download.useSetting")}</option>
              {ALLOWED_HEIGHTS.map((height) => (
                <option key={height} value={height}>
                  {height}p
                </option>
              ))}
            </Select>
          </Field>
          <Field id="opt-subs" label={t("download.subtitles")}>
            <Select
              id="opt-subs"
              value={value.subtitles == null ? DEFAULT : value.subtitles ? "yes" : "no"}
              onChange={(event) =>
                set({ subtitles: event.target.value === DEFAULT ? null : event.target.value === "yes" })
              }
            >
              <option value={DEFAULT}>{t("download.useSetting")}</option>
              <option value="yes">{t("common.yes")}</option>
              <option value="no">{t("common.no")}</option>
            </Select>
          </Field>
          <Field id="opt-sb" label={t("download.sponsorblock")}>
            <Select
              id="opt-sb"
              value={value.sponsorblock ?? DEFAULT}
              onChange={(event) =>
                set({ sponsorblock: SPONSORBLOCK_MODES.find((mode) => mode === event.target.value) ?? null })
              }
            >
              <option value={DEFAULT}>{t("download.useSetting")}</option>
              {SPONSORBLOCK_MODES.map((mode) => (
                <option key={mode} value={mode}>
                  {t(`sponsorblock.${mode}`)}
                </option>
              ))}
            </Select>
          </Field>
          <p className="text-sm text-fg-muted sm:col-span-3">{t("download.optionsHint")}</p>
        </div>
      )}
    </div>
  );
}
