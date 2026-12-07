import clsx from "clsx";
import { NavLink } from "react-router";
import { useI18n } from "../../i18n/useI18n.ts";
import { Logo } from "./Logo.tsx";
import { NAV_ITEMS } from "./nav.ts";
import type { AppStatus } from "./useAppStatus.ts";

function CountBadge({ count, label }: { count: number; label: string }) {
  if (count <= 0) return null;
  return (
    <span
      aria-label={label}
      className="tabular inline-flex min-w-5 items-center justify-center rounded-full bg-primary px-1.5 text-xs font-bold text-on-primary"
    >
      {count > 99 ? "99+" : count}
    </span>
  );
}

function EngineStatus({ status }: { status: AppStatus }) {
  const { t } = useI18n();
  const tone =
    status.connection === "open" ? "bg-success" : status.connection === "lost" ? "bg-danger" : "bg-warning";
  const text =
    status.connection === "open" && status.version
      ? t("nav.engineOnline", { version: status.version })
      : status.connection === "lost"
        ? t("nav.engineOffline")
        : t("nav.engineConnecting");
  return (
    <p className="flex items-center gap-2 text-xs text-fg-muted">
      <span aria-hidden className={clsx("size-2 rounded-full", tone)} />
      {text}
    </p>
  );
}

export function Sidebar({ status }: { status: AppStatus }) {
  const { t } = useI18n();
  return (
    <aside className="fixed inset-y-0 left-0 z-30 hidden w-60 flex-col border-r border-border bg-surface px-4 py-6 lg:flex">
      <div className="px-2">
        <Logo />
      </div>
      <nav aria-label={t("nav.main")} className="mt-10 flex flex-col gap-1">
        {NAV_ITEMS.map((item) => (
          <NavLink
            key={item.to}
            to={item.to}
            end={item.to === "/"}
            className={({ isActive }) =>
              clsx(
                "group flex min-h-10 items-center gap-3 rounded-md px-3 text-sm font-medium transition-colors duration-150",
                isActive ? "bg-surface-3 text-fg" : "text-fg-muted hover:bg-surface-2 hover:text-fg",
              )
            }
          >
            {({ isActive }) => (
              <>
                <item.icon
                  aria-hidden
                  className={clsx("size-5", isActive ? "text-primary" : "text-fg-subtle group-hover:text-fg-muted")}
                  strokeWidth={1.75}
                />
                <span className="flex-1">{t(item.label)}</span>
                {item.showsActiveCount && (
                  <CountBadge count={status.activeCount} label={t("nav.activeCount", { count: status.activeCount })} />
                )}
              </>
            )}
          </NavLink>
        ))}
      </nav>
      <div className="mt-auto rounded-md border border-border bg-surface-2/60 px-3 py-2.5">
        <EngineStatus status={status} />
      </div>
    </aside>
  );
}

export function TopBar({ status }: { status: AppStatus }) {
  return (
    <header className="sticky top-0 z-30 flex h-14 items-center justify-between border-b border-border bg-bg/90 px-4 backdrop-blur lg:hidden">
      <Logo />
      <EngineStatus status={status} />
    </header>
  );
}

export function BottomTabs({ status }: { status: AppStatus }) {
  const { t } = useI18n();
  return (
    <nav
      aria-label={t("nav.main")}
      className="pb-safe fixed inset-x-0 bottom-0 z-30 border-t border-border bg-surface/95 backdrop-blur lg:hidden"
    >
      <ul className="grid h-14 grid-cols-4">
        {NAV_ITEMS.map((item) => (
          <li key={item.to} className="flex">
            <NavLink
              to={item.to}
              end={item.to === "/"}
              className={({ isActive }) =>
                clsx(
                  "relative flex flex-1 flex-col items-center justify-center gap-0.5 text-xs font-medium",
                  isActive ? "text-primary" : "text-fg-muted",
                )
              }
            >
              <span className="relative">
                <item.icon aria-hidden className="size-5" strokeWidth={1.75} />
                {item.showsActiveCount && status.activeCount > 0 && (
                  <span className="absolute -top-1.5 -right-2.5">
                    <CountBadge count={status.activeCount} label={t("nav.activeCount", { count: status.activeCount })} />
                  </span>
                )}
              </span>
              {t(item.label)}
            </NavLink>
          </li>
        ))}
      </ul>
    </nav>
  );
}

