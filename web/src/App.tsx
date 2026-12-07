import { QueryClientProvider, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { BrowserRouter, Navigate, Route, Routes } from "react-router";
import { startLiveEvents } from "./api/events.ts";
import { useSettings } from "./api/queries.ts";
import { createQueryClient } from "./api/queryClient.ts";
import { AppShell } from "./components/layout/AppShell.tsx";
import { ToastProvider } from "./components/toast/ToastProvider.tsx";
import { I18nProvider } from "./i18n/I18nProvider.tsx";
import { DownloadScreen } from "./screens/download/DownloadScreen.tsx";
import { LibraryScreen } from "./screens/library/LibraryScreen.tsx";
import { QueueScreen } from "./screens/queue/QueueScreen.tsx";
import { SettingsScreen } from "./screens/settings/SettingsScreen.tsx";

function LiveEvents() {
  const client = useQueryClient();
  useEffect(() => startLiveEvents(client), [client]);
  return null;
}

function LocalizedApp() {
  const settings = useSettings();
  return (
    <I18nProvider setting={settings.data?.language}>
      <ToastProvider>
        <LiveEvents />
        <AppShell>
          <Routes>
            <Route path="/" element={<DownloadScreen />} />
            <Route path="/queue" element={<QueueScreen />} />
            <Route path="/library" element={<LibraryScreen />} />
            <Route path="/settings" element={<SettingsScreen />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </AppShell>
      </ToastProvider>
    </I18nProvider>
  );
}

export function App() {
  const [client] = useState(createQueryClient);
  return (
    <QueryClientProvider client={client}>
      <BrowserRouter>
        <LocalizedApp />
      </BrowserRouter>
    </QueryClientProvider>
  );
}
