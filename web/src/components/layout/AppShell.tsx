import type { ReactNode } from "react";
import { useI18n } from "../../i18n/useI18n.ts";
import { ConnectionBanner } from "./ConnectionBanner.tsx";
import { LinkNoticeBanner } from "./LinkNoticeBanner.tsx";
import { BottomTabs, Sidebar, TopBar } from "./Navigation.tsx";
import { useAppStatus } from "./useAppStatus.ts";

export function AppShell({ children }: { children: ReactNode }) {
  const { t } = useI18n();
  const status = useAppStatus();
  return (
    <div className="min-h-dvh">
      <a
        href="#main"
        className="sr-only z-50 rounded-md bg-primary px-4 py-2 font-semibold text-on-primary focus:not-sr-only focus:fixed focus:top-3 focus:left-3"
      >
        {t("app.skipToContent")}
      </a>
      <Sidebar status={status} />
      <TopBar status={status} />
      <div className="lg:pl-60">
        <ConnectionBanner visible={status.connection === "lost"} />
        <LinkNoticeBanner />
        <main id="main" tabIndex={-1} className="mx-auto w-full max-w-[1200px] px-4 pt-6 pb-28 outline-none sm:px-6 lg:px-10 lg:pt-10 lg:pb-16">
          {children}
        </main>
      </div>
      <BottomTabs status={status} />
    </div>
  );
}
