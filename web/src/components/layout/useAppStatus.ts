import { useSyncExternalStore } from "react";
import { connectionStore, type ConnectionStatus } from "../../api/connection.ts";
import { useHealth, useJobs } from "../../api/queries.ts";

export interface AppStatus {
  connection: ConnectionStatus;
  version: string | null;
  activeCount: number;
}

export function useConnectionStatus(): ConnectionStatus {
  return useSyncExternalStore(connectionStore.subscribe, connectionStore.getSnapshot);
}

export function useAppStatus(): AppStatus {
  const sse = useConnectionStatus();
  const health = useHealth();
  const active = useJobs("active", null);
  const connection: ConnectionStatus = health.isError ? "lost" : sse;
  return {
    connection,
    version: health.data?.version ?? null,
    activeCount: active.data?.total ?? 0,
  };
}
