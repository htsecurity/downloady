import { Check, Copy, Eye, EyeOff, Puzzle } from "lucide-react";
import { useState } from "react";
import { useToken } from "../../../api/useToken.ts";
import { useToast } from "../../../components/toast/useToast.ts";
import { IconButton } from "../../../components/ui/IconButton.tsx";
import type { MessageKey } from "../../../i18n/es.ts";
import { useI18n } from "../../../i18n/useI18n.ts";
import { Section } from "../Section.tsx";

const MASK = "•".repeat(24);

function Steps({ title, steps }: { title: string; steps: string }) {
  return (
    <div className="rounded-md border border-border bg-surface-2/50 p-4">
      <h3 className="text-sm font-semibold text-fg">{title}</h3>
      <ol className="mt-2 flex list-decimal flex-col gap-1.5 pl-5 text-sm text-fg-muted marker:text-fg-subtle">
        {steps.split("|").map((step) => (
          <li key={step} className="[overflow-wrap:anywhere]">
            {step}
          </li>
        ))}
      </ol>
    </div>
  );
}

export function ExtensionSection() {
  const { t } = useI18n();
  const toast = useToast();
  const token = useToken();
  const [visible, setVisible] = useState(false);
  const [copied, setCopied] = useState(false);

  const copy = async () => {
    if (!token) return;
    try {
      await navigator.clipboard.writeText(token);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
      toast({ message: t("settings.ext.copied") });
    } catch {
      toast({ tone: "error", message: t("settings.ext.copyFailed") });
    }
  };
  const label: MessageKey = visible ? "common.hide" : "common.show";

  return (
    <Section id="extension" title={t("settings.ext.title")} icon={Puzzle}>
      <p className="text-sm text-fg-muted">{t("settings.ext.intro")}</p>
      <div className="flex flex-col gap-1.5">
        <span id="token-label" className="text-sm font-medium text-fg">
          {t("settings.ext.token")}
        </span>
        {token ? (
          <div className="flex items-center gap-1 rounded-md border border-border bg-surface-2 py-1 pr-1 pl-3">
            <code aria-labelledby="token-label" className="min-w-0 flex-1 truncate font-mono text-sm text-fg select-all">
              {visible ? token : MASK}
            </code>
            <IconButton label={t(label)} onClick={() => setVisible((v) => !v)} aria-pressed={visible}>
              {visible ? <EyeOff aria-hidden className="size-4" strokeWidth={1.75} /> : <Eye aria-hidden className="size-4" strokeWidth={1.75} />}
            </IconButton>
            <IconButton label={copied ? t("common.copied") : t("common.copy")} onClick={() => void copy()}>
              {copied ? <Check aria-hidden className="size-4 text-success" strokeWidth={2} /> : <Copy aria-hidden className="size-4" strokeWidth={1.75} />}
            </IconButton>
          </div>
        ) : (
          <p className="text-sm text-warning">{t("settings.ext.tokenMissing")}</p>
        )}
      </div>
      <div className="grid gap-3 md:grid-cols-2">
        <Steps title={t("settings.ext.chrome")} steps={t("settings.ext.chromeSteps")} />
        <Steps title={t("settings.ext.firefox")} steps={t("settings.ext.firefoxSteps")} />
      </div>
    </Section>
  );
}
