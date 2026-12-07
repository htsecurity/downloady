import { TriangleAlert, X } from "lucide-react";
import { dismissLinkNotice } from "../../api/token.ts";
import { useLinkRefused } from "../../api/useToken.ts";
import { useI18n } from "../../i18n/useI18n.ts";
import { IconButton } from "../ui/IconButton.tsx";

/** A `#token=` link was refused but the browser kept its working token. */
export function LinkNoticeBanner() {
  const { t } = useI18n();
  const visible = useLinkRefused();
  if (!visible) return null;
  return (
    <div role="alert" className="flex items-center gap-x-3 border-b border-warning/30 bg-warning/10 py-1.5 pr-2 pl-4 lg:pl-8">
      <TriangleAlert aria-hidden className="size-5 shrink-0 text-warning" strokeWidth={1.75} />
      <p className="min-w-0 flex-1 py-1 text-sm text-fg">{t("connect.linkRefusedKept")}</p>
      <IconButton label={t("common.close")} onClick={dismissLinkNotice}>
        <X aria-hidden className="size-4" strokeWidth={1.75} />
      </IconButton>
    </div>
  );
}
