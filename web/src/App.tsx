import { QueryClientProvider, useQueryClient, type QueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { BrowserRouter, Navigate, Route, Routes } from "react-router";
import { startLiveEvents } from "./api/events.ts";
import { useSettings } from "./api/queries.ts";
import { createQueryClient } from "./api/queryClient.ts";
import { getToken, tokenStore } from "./api/token.ts";
import { useToken, useVerifyingLink } from "./api/useToken.ts";
import { AppShell } from "./components/layout/AppShell.tsx";
import { ToastProvider } from "./components/toast/ToastProvider.tsx";
import { I18nProvider } from "./i18n/I18nProvider.tsx";
import { ConnectingScreen, ConnectScreen } from "./screens/connect/ConnectScreen.tsx";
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

/** Without an accepted token nothing authenticated runs (no queries, no EventSource). */
function TokenGate() {
  const token = useToken();
  const verifying = useVerifyingLink();
  if (verifying || !token) {
    return <I18nProvider>{verifying ? <ConnectingScreen /> : <ConnectScreen />}</I18nProvider>;
  }
  return <LocalizedApp key={token} />;
}

/**
 * Cached answers belong to the token that fetched them: drop them whenever the token changes
 * (verified link, another tab, 401). Store listeners run before React re-renders.
 */
function useClearCacheOnTokenChange(client: QueryClient): void {
  useEffect(() => {
    let last = getToken();
    return tokenStore.subscribe(() => {
      const next = getToken();
      if (next === last) return;
      last = next;
      client.clear();
    });
  }, [client]);
}

export function App() {
  const [client] = useState(createQueryClient);
  useClearCacheOnTokenChange(client);
  return (
    <QueryClientProvider client={client}>
      <BrowserRouter>
        <TokenGate />
      </BrowserRouter>
    </QueryClientProvider>
  );
}
