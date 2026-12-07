import { QueryClient } from "@tanstack/react-query";
import { queryKeys } from "./cache.ts";
import { connectionStore } from "./connection.ts";
import { startLiveEvents } from "./events.ts";
import { getToken, resetTokenCache, setToken } from "./token.ts";
import { JobSchema, type JobList } from "./schemas.ts";
import { sampleJob, sampleSettings } from "../test/fixtures/samples.ts";

type Handler = (event: Event) => void;

class ControlledEventSource {
  static instances: ControlledEventSource[] = [];
  readonly url: string;
  onopen: Handler | null = null;
  onerror: Handler | null = null;
  closed = false;
  private handlers = new Map<string, Handler>();

  constructor(url: string) {
    this.url = url;
    ControlledEventSource.instances.push(this);
  }
  addEventListener(type: string, handler: Handler): void {
    this.handlers.set(type, handler);
  }
  close(): void {
    this.closed = true;
  }
  emit(type: string, data: unknown): void {
    this.handlers.get(type)?.(new MessageEvent(type, { data: JSON.stringify(data) }));
  }
}

const latest = () => ControlledEventSource.instances[ControlledEventSource.instances.length - 1];

describe("startLiveEvents", () => {
  let client: QueryClient;
  let stop: () => void;

  beforeEach(() => {
    vi.useFakeTimers();
    ControlledEventSource.instances = [];
    vi.stubGlobal("EventSource", ControlledEventSource);
    client = new QueryClient();
    stop = startLiveEvents(client);
  });

  afterEach(() => {
    stop();
    vi.useRealTimers();
    vi.unstubAllGlobals();
    window.localStorage.clear();
    resetTokenCache();
  });

  test("job events update the cached lists and settings events replace settings", () => {
    client.setQueryData<JobList>(queryKeys.jobs("all", null), { items: [], total: 0 });
    latest()?.onopen?.(new Event("open"));

    latest()?.emit("job", sampleJob);
    latest()?.emit("settings", sampleSettings);
    latest()?.emit("job", { broken: true });

    expect(client.getQueryData<JobList>(queryKeys.jobs("all", null))?.items).toEqual([JobSchema.parse(sampleJob)]);
    expect(client.getQueryData(queryKeys.settings)).toEqual(sampleSettings);
    expect(connectionStore.getSnapshot()).toBe("open");
  });

  test("job_removed events drop the job", () => {
    client.setQueryData<JobList>(queryKeys.jobs("all", null), { items: [JobSchema.parse(sampleJob)], total: 1 });
    latest()?.emit("job_removed", { id: sampleJob.id });
    expect(client.getQueryData<JobList>(queryKeys.jobs("all", null))?.total).toBe(0);
  });

  test("reports lost after a grace period, reconnects with backoff and refetches on reopen", () => {
    latest()?.onopen?.(new Event("open"));
    const invalidate = vi.spyOn(client, "invalidateQueries");

    latest()?.onerror?.(new Event("error"));
    vi.advanceTimersByTime(1_000);
    latest()?.onerror?.(new Event("error"));
    vi.advanceTimersByTime(2_000);
    expect(connectionStore.getSnapshot()).toBe("lost");

    latest()?.onopen?.(new Event("open"));
    expect(connectionStore.getSnapshot()).toBe("open");
    expect(invalidate).toHaveBeenCalledWith({ queryKey: queryKeys.jobsRoot });
    expect(invalidate).toHaveBeenCalledWith({ queryKey: queryKeys.health });
    expect(ControlledEventSource.instances.length).toBe(3);
    expect(latest()?.url).toContain("/api/events");
  });

  test("manual retry opens a new connection immediately", () => {
    const before = ControlledEventSource.instances.length;
    connectionStore.retry();
    expect(ControlledEventSource.instances.length).toBe(before + 1);
    expect(connectionStore.getSnapshot()).toBe("connecting");
  });

  test("a refused token on the stream is noticed (probe through request) and forgotten", async () => {
    setToken("old-token-00000001");
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValue(new Response(JSON.stringify({ detail: "invalid_token" }), { status: 401 }));
    vi.stubGlobal("fetch", fetchMock);

    latest()?.onerror?.(new Event("error"));
    await vi.advanceTimersByTimeAsync(0);

    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(fetchMock.mock.calls[0]?.[0]).toMatch(/^\/api\/jobs/);
    expect(getToken()).toBeNull();
  });

  test("Retry also checks the token, and probes never overlap", async () => {
    setToken("old-token-00000001");
    let answer: (response: Response) => void = () => undefined;
    const fetchMock = vi.fn<typeof fetch>().mockImplementation(
      () => new Promise<Response>((resolve) => { answer = resolve; }),
    );
    vi.stubGlobal("fetch", fetchMock);

    connectionStore.retry();
    expect(fetchMock).toHaveBeenCalledTimes(1); // Retry itself probes the token
    latest()?.onerror?.(new Event("error"));
    expect(fetchMock).toHaveBeenCalledTimes(1); // no second probe while one is in flight

    answer(new Response(JSON.stringify({ detail: "invalid_token" }), { status: 401 }));
    await vi.advanceTimersByTimeAsync(0);
    expect(getToken()).toBeNull();
  });
});
