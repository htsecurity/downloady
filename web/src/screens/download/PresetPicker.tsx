import clsx from "clsx";
import { useRef, type KeyboardEvent } from "react";
import { PRESETS, type Preset } from "../../api/schemas.ts";
import { presetHintKey, presetKey } from "../../i18n/messages.ts";
import { useI18n } from "../../i18n/useI18n.ts";

interface PresetPickerProps {
  value: Preset;
  onChange: (preset: Preset) => void;
}

const NEXT_KEYS = new Set(["ArrowRight", "ArrowDown"]);
const PREV_KEYS = new Set(["ArrowLeft", "ArrowUp"]);

/** Segmented control (ARIA radiogroup with roving tabindex). */
export function PresetPicker({ value, onChange }: PresetPickerProps) {
  const { t } = useI18n();
  const refs = useRef<(HTMLButtonElement | null)[]>([]);

  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    const step = NEXT_KEYS.has(event.key) ? 1 : PREV_KEYS.has(event.key) ? -1 : 0;
    if (!step) return;
    event.preventDefault();
    const index = (PRESETS.indexOf(value) + step + PRESETS.length) % PRESETS.length;
    const next = PRESETS[index] ?? value;
    onChange(next);
    refs.current[index]?.focus();
  };

  return (
    <div className="flex flex-col gap-2">
      <span id="preset-label" className="label-caps text-fg-muted">
        {t("download.presetLabel")}
      </span>
      <div
        role="radiogroup"
        aria-labelledby="preset-label"
        aria-describedby="preset-hint"
        onKeyDown={onKeyDown}
        className="grid grid-cols-2 gap-1 rounded-lg border border-border bg-surface p-1 sm:grid-cols-3 xl:flex"
      >
        {PRESETS.map((preset, index) => {
          const selected = preset === value;
          return (
            <button
              key={preset}
              ref={(node) => {
                refs.current[index] = node;
              }}
              type="button"
              role="radio"
              aria-checked={selected}
              tabIndex={selected ? 0 : -1}
              onClick={() => onChange(preset)}
              className={clsx(
                "min-h-11 rounded-md px-3 text-sm font-medium transition-colors duration-150 lg:min-h-10 xl:flex-1",
                preset === "auto" && "col-span-2 sm:col-span-1",
                selected ? "bg-surface-3 text-fg ring-1 ring-border-strong ring-inset" : "text-fg-muted hover:bg-surface-2 hover:text-fg",
              )}
            >
              {selected && <span aria-hidden className="mr-2 inline-block size-1.5 -translate-y-0.5 rounded-full bg-primary" />}
              {t(presetKey(preset))}
            </button>
          );
        })}
      </div>
      <p id="preset-hint" className="text-sm text-fg-muted">
        {t(presetHintKey(value))}
      </p>
    </div>
  );
}
