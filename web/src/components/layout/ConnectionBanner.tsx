import { WifiOff } from "lucide-react";
import { connectionStore } from "../../api/connection.ts";
import { useI18n } from "../../i18n/useI18n.ts";
import { Button } from "../ui/Button.tsx";

export function ConnectionBanner({ visible }: { visible: boolean }) {
  const { t } = useI18n();
  if (!visible) return null;
  return (
    <div
      role="alert"
      className="flex flex-wrap items-center gap-x-4 gap-y-2 border-b border-danger/30 bg-danger/10 px-4 py-2.5 lg:px-8"
    >
      <WifiOff aria-hidden className="size-5 shrink-0 text-danger" strokeWidth={1.75} />
      <div className="min-w-0 flex-1">
        <p className="text-sm font-semibold text-fg">{t("connection.lost")}</p>
        <p className="text-sm text-fg-muted">{t("connection.lostHint")}</p>
      </div>
      <Button onClick={() => connectionStore.retry()}>{t("connection.retry")}</Button>
    </div>
  );
}
