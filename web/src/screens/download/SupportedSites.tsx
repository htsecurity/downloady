import { useI18n } from "../../i18n/useI18n.ts";
import { KNOWN_PLATFORM_NAMES } from "../../lib/platforms.ts";

export function SupportedSites() {
  const { t } = useI18n();
  return (
    <section aria-labelledby="supported-title" className="flex flex-col gap-3">
      <h2 id="supported-title" className="label-caps text-fg-muted">
        {t("download.supported")}
      </h2>
      <ul className="flex flex-wrap gap-1.5">
        {KNOWN_PLATFORM_NAMES.map((name) => (
          <li key={name} className="rounded-full border border-border px-2.5 py-1 text-xs font-medium text-fg-muted">
            {name}
          </li>
        ))}
        <li className="px-1 py-1 text-xs font-medium text-fg-subtle">{t("download.andMore")}</li>
      </ul>
    </section>
  );
}
