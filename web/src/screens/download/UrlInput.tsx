import clsx from "clsx";
import { X } from "lucide-react";
import { useMemo, type KeyboardEvent, type Ref } from "react";
import { PlatformChip } from "../../components/ui/Badges.tsx";
import { useI18n } from "../../i18n/useI18n.ts";
import { detectPlatform } from "../../lib/platforms.ts";
import { MAX_URLS_PER_REQUEST, parseLinks } from "../../lib/urls.ts";

const MAX_CHIPS = 6;

interface UrlInputProps {
  value: string;
  onChange: (value: string) => void;
  onSubmit: () => void;
  dragging?: boolean;
  ref?: Ref<HTMLTextAreaElement>;
}

export function UrlInput({ value, onChange, onSubmit, dragging = false, ref }: UrlInputProps) {
  const { t } = useI18n();
  const links = useMemo(() => parseLinks(value), [value]);
  const chips = links.valid.slice(0, MAX_CHIPS).map((url) => ({ url, ...detectPlatform(url) }));
  const extra = links.valid.length - chips.length;
  const lines = Math.min(6, Math.max(2, value.split("\n").length));

  const onKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === "Enter" && (event.metaKey || event.ctrlKey)) {
      event.preventDefault();
      onSubmit();
    }
  };

  return (
    <div className="flex flex-col gap-2">
      <label htmlFor="url-input" className="sr-only">
        {t("download.inputLabel")}
      </label>
      <div
        className={clsx(
          "relative rounded-xl border bg-surface-2 transition-colors duration-150 focus-within:border-primary",
          dragging ? "border-primary bg-primary/5" : "border-border-strong hover:border-fg-subtle/50",
        )}
      >
        <textarea
          id="url-input"
          ref={ref}
          value={value}
          rows={lines}
          spellCheck={false}
          autoCapitalize="off"
          autoCorrect="off"
          autoComplete="off"
          inputMode="url"
          placeholder={t("download.inputPlaceholder")}
          aria-describedby="url-hint"
          onChange={(event) => onChange(event.target.value)}
          onKeyDown={onKeyDown}
          className="block w-full resize-none bg-transparent px-4 py-4 pr-14 font-mono text-[15px] leading-6 text-fg outline-none placeholder:font-sans placeholder:text-fg-subtle sm:px-5 sm:text-base"
        />
        {value && (
          <button
            type="button"
            onClick={() => onChange("")}
            aria-label={t("download.clear")}
            title={t("download.clear")}
            className="absolute top-2 right-2 flex size-11 items-center justify-center rounded-md text-fg-muted hover:bg-surface-3 hover:text-fg lg:size-9"
          >
            <X aria-hidden className="size-5" strokeWidth={1.75} />
          </button>
        )}
        {dragging && (
          <div className="pointer-events-none absolute inset-0 flex items-center justify-center rounded-xl text-sm font-semibold text-primary">
            {t("download.dropHere")}
          </div>
        )}
      </div>
      <div id="url-hint" className="flex min-h-6 flex-wrap items-center gap-1.5 text-sm text-fg-muted" aria-live="polite">
        {links.valid.length === 0 ? (
          <span>{t("download.inputHint")}</span>
        ) : (
          <>
            <span className="tabular mr-1 font-medium text-fg">
              {links.valid.length === 1 ? t("download.oneLink") : t("download.linkCount", { count: links.valid.length })}
            </span>
            {chips.map((chip) => (
              <PlatformChip key={chip.url} platform={chip.key} name={chip.name} />
            ))}
            {extra > 0 && <span className="text-xs">+{extra}</span>}
          </>
        )}
      </div>
      {links.invalid.length > 0 && (
        <p className="text-sm text-warning">{t("download.invalidLinks", { count: links.invalid.length })}</p>
      )}
      {links.valid.length > MAX_URLS_PER_REQUEST && (
        <p className="text-sm text-danger" role="alert">
          {t("download.tooMany", { max: MAX_URLS_PER_REQUEST })}
        </p>
      )}
    </div>
  );
}
