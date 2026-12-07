/** Pure cache updaters shared by SSE events and mutations (unit-tested). */
import type { InfiniteData, QueryClient } from "@tanstack/react-query";
import type { JobsFilter } from "./endpoints.ts";
import {
  ACTIVE_STATUSES,
  type Job,
  type JobList,
  type LibraryItem,
  type LibraryList,
  type Settings,
} from "./schemas.ts";

export const queryKeys = {
  jobsRoot: ["jobs"] as const,
  jobs: (status: JobsFilter, parentId: string | null) => ["jobs", status, parentId] as const,
  libraryRoot: ["library"] as const,
  facets: ["facets"] as const,
  libraryItem: (id: string) => ["library-item", id] as const,
  settings: ["settings"] as const,
  system: ["system"] as const,
  health: ["health"] as const,
  inspect: (url: string) => ["inspect", url] as const,
};

export function statusMatches(filter: JobsFilter, job: Job): boolean {
  if (filter === "all") return true;
  const active = ACTIVE_STATUSES.has(job.status);
  return filter === "active" ? active : !active;
}

/** Insert/replace/remove `job` in one cached list according to that list's filter. */
export function applyJobToList(
  list: JobList,
  job: Job,
  status: JobsFilter,
  parentId: string | null,
): JobList {
  const belongs = (job.parent_id ?? null) === parentId && statusMatches(status, job);
  const index = list.items.findIndex((item) => item.id === job.id);
  if (index >= 0) {
    if (belongs) return { ...list, items: list.items.map((item, i) => (i === index ? job : item)) };
    return { items: list.items.filter((item) => item.id !== job.id), total: Math.max(0, list.total - 1) };
  }
  if (!belongs) return list;
  return { items: [job, ...list.items], total: list.total + 1 };
}

export function removeJobFromList(list: JobList, jobId: string): JobList {
  const items = list.items.filter((item) => item.id !== jobId && item.parent_id !== jobId);
  const removed = list.items.length - items.length;
  return removed ? { items, total: Math.max(0, list.total - removed) } : list;
}

function forEachJobsQuery(
  client: QueryClient,
  update: (list: JobList, status: JobsFilter, parentId: string | null) => JobList,
): void {
  for (const query of client.getQueryCache().findAll({ queryKey: queryKeys.jobsRoot })) {
    const [, status, parentId] = query.queryKey as [string, JobsFilter, string | null];
    const current = client.getQueryData<JobList>(query.queryKey);
    if (!current) continue;
    const next = update(current, status, parentId);
    if (next !== current) client.setQueryData(query.queryKey, next);
  }
}

export function upsertJob(client: QueryClient, job: Job): void {
  forEachJobsQuery(client, (list, status, parentId) => applyJobToList(list, job, status, parentId));
}

export function removeJob(client: QueryClient, jobId: string): void {
  forEachJobsQuery(client, (list) => removeJobFromList(list, jobId));
}

export function applyLibraryEvent(
  client: QueryClient,
  action: "added" | "removed" | "updated",
  item: LibraryItem,
): void {
  if (action === "removed") {
    client.removeQueries({ queryKey: queryKeys.libraryItem(item.id), type: "inactive" });
    client.setQueriesData<InfiniteData<LibraryList>>({ queryKey: queryKeys.libraryRoot }, (data) =>
      data
        ? {
            ...data,
            pages: data.pages.map((page) => ({
              items: page.items.filter((entry) => entry.id !== item.id),
              total: page.items.some((entry) => entry.id === item.id) ? page.total - 1 : page.total,
            })),
          }
        : data,
    );
  } else {
    client.setQueryData(queryKeys.libraryItem(item.id), item);
  }
  void client.invalidateQueries({ queryKey: queryKeys.libraryRoot });
  void client.invalidateQueries({ queryKey: queryKeys.facets });
}

export function applySettings(client: QueryClient, settings: Settings): void {
  client.setQueryData(queryKeys.settings, settings);
}
