import { Download, Library, ListVideo, Settings } from "lucide-react";
import type { MessageKey } from "../../i18n/es.ts";

export interface NavItem {
  to: string;
  label: MessageKey;
  icon: typeof Download;
  showsActiveCount?: boolean;
}

export const NAV_ITEMS: readonly NavItem[] = [
  { to: "/", label: "nav.download", icon: Download },
  { to: "/queue", label: "nav.queue", icon: ListVideo, showsActiveCount: true },
  { to: "/library", label: "nav.library", icon: Library },
  { to: "/settings", label: "nav.settings", icon: Settings },
];
