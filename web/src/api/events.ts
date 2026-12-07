import type { QueryClient } from "@tanstack/react-query";
import { request } from "./client.ts";
import { applyLibraryEvent, applySettings, queryKeys, removeJob, upsertJob } from "./cache.ts";
import { connectionStore } from "./connection.ts";
import {
  JobRemovedEventSchema,
  JobSchema,
  LibraryEventSchema,
  SettingsSchema,
} from "./schemas.ts";
import { eventsUrl } from "./token.ts";

const BACKOFF_START_MS = 1_000;
const BACKOFF_MAX_MS = 15_000;
/** Grace period before the "connection lost" banner shows (avoids flicker on reloads). */
const LOST_GRACE_MS = 2_500;

/**
 * EventSource never sees the HTTP status, so a refused token looks like a dropped connection.
 * This authenticated request goes through request(), which forgets the token on a 401 and
 * sends the user to the connect screen. Any other outcome changes nothing.
 */
function probeToken(): Promise<void> {
  return request("GET", "/api/jobs", { query: { limit: 1 } });
}

function parseData(event: Event): unknown {
  if (!(event instanceof MessageEvent) || typeof event.data !== "string") return null;
  try {
    return JSON.parse(event.data) as unknown;
  } catch {
    return null;
  }
}

function attachHandlers(source: EventSource, client: QueryClient): void {
  source.addEventListener("job", (event) => {
    const parsed = JobSchema.safeParse(parseData(event));
    if (parsed.success) upsertJob(client, parsed.data);
  });
  source.addEventListener("job_removed", (event) => {
    const parsed = JobRemovedEventSchema.safeParse(parseData(event));
    if (parsed.success) removeJob(client, parsed.data.id);
  });
  source.addEventListener("library", (event) => {
    const parsed = LibraryEventSchema.safeParse(parseData(event));
    if (parsed.success) applyLibraryEvent(client, parsed.data.action, parsed.data.item);
  });
  source.addEventListener("settings", (event) => {
    const parsed = SettingsSchema.safeParse(parseData(event));
    if (parsed.success) applySettings(client, parsed.data);
  });
}

/**
 * Opens /api/events and keeps the react-query cache in sync. Reconnects with
 * exponential backoff and refetches lists after every reconnect. Returns a stop function.
 */
export function startLiveEvents(client: QueryClient, probe: () => Promise<void> = probeToken): () => void {
  let source: EventSource | null = null;
  let retryTimer: ReturnType<typeof setTimeout> | undefined;
  let lostTimer: ReturnType<typeof setTimeout> | undefined;
  let lostPending = false;
  let delay = BACKOFF_START_MS;
  let hadConnection = false;
  let stopped = false;
  let probing = false;

  const checkToken = (): void => {
    if (probing) return;
    probing = true;
    void probe()
      .catch(() => undefined) // Only the 401 side effect in request() matters here.
      .finally(() => {
        probing = false;
      });
  };

  const connect = (): void => {
    clearTimeout(retryTimer);
    source?.close();
    source = new EventSource(eventsUrl());
    attachHandlers(source, client);
    source.onopen = () => {
      clearTimeout(lostTimer);
      lostPending = false;
      delay = BACKOFF_START_MS;
      connectionStore.set("open");
      if (hadConnection) {
        void client.invalidateQueries({ queryKey: queryKeys.jobsRoot });
        void client.invalidateQueries({ queryKey: queryKeys.libraryRoot });
        void client.invalidateQueries({ queryKey: queryKeys.facets });
        void client.invalidateQueries({ queryKey: queryKeys.settings });
        void client.invalidateQueries({ queryKey: queryKeys.health });
      }
      hadConnection = true;
    };
    source.onerror = () => {
      source?.close();
      source = null;
      if (stopped) return;
      checkToken();
      if (!lostPending) {
        lostPending = true;
        lostTimer = setTimeout(() => connectionStore.set("lost"), LOST_GRACE_MS);
      }
      retryTimer = setTimeout(connect, delay);
      delay = Math.min(delay * 2, BACKOFF_MAX_MS);
    };
  };

  connectionStore.setRetryHandler(() => {
    delay = BACKOFF_START_MS;
    clearTimeout(lostTimer);
    lostPending = false;
    connectionStore.set("connecting");
    void client.invalidateQueries({ queryKey: queryKeys.health });
    checkToken();
    connect();
  });
  connect();

  return () => {
    stopped = true;
    clearTimeout(retryTimer);
    clearTimeout(lostTimer);
    source?.close();
    connectionStore.setRetryHandler(null);
  };
}
