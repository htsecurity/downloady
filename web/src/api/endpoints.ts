import { request } from "./client.ts";
import {
  ClearResultSchema,
  CreatedJobsSchema,
  HealthSchema,
  InspectResultSchema,
  JobListSchema,
  JobSchema,
  LibraryFacetsSchema,
  LibraryItemSchema,
  LibraryListSchema,
  SettingsSchema,
  SystemInfoSchema,
  type CreateJobsRequest,
  type MediaKind,
  type Settings,
} from "./schemas.ts";

export type JobsFilter = "active" | "finished" | "all";
export type LibrarySort = "newest" | "oldest" | "title" | "artist" | "size";

export interface JobsQuery {
  status: JobsFilter;
  parentId: string | null;
  limit?: number;
}

export interface LibraryQuery {
  q: string;
  kind: MediaKind | null;
  platform: string | null;
  sort: LibrarySort;
}

export const LIBRARY_PAGE_SIZE = 60;
const id = (value: string): string => encodeURIComponent(value);

export const api = {
  health: () => request("GET", "/api/health", { schema: HealthSchema }),
  inspect: (url: string, signal?: AbortSignal) =>
    request("POST", "/api/inspect", {
      body: { url },
      schema: InspectResultSchema,
      ...(signal ? { signal } : {}),
    }),
  createJobs: (body: CreateJobsRequest) =>
    request("POST", "/api/jobs", { body, schema: CreatedJobsSchema }),
  listJobs: ({ status, parentId, limit = 100 }: JobsQuery) =>
    request("GET", "/api/jobs", {
      query: { status, parent_id: parentId, limit },
      schema: JobListSchema,
    }),
  cancelJob: (jobId: string) =>
    request("POST", `/api/jobs/${id(jobId)}/cancel`, { schema: JobSchema }),
  retryJob: (jobId: string) =>
    request("POST", `/api/jobs/${id(jobId)}/retry`, { schema: JobSchema }),
  removeJob: (jobId: string) => request("DELETE", `/api/jobs/${id(jobId)}`),
  clearFinished: () => request("POST", "/api/jobs/clear", { schema: ClearResultSchema }),
  listLibrary: (query: LibraryQuery, offset: number) =>
    request("GET", "/api/library", {
      query: {
        q: query.q.trim(),
        kind: query.kind,
        platform: query.platform,
        sort: query.sort,
        limit: LIBRARY_PAGE_SIZE,
        offset,
      },
      schema: LibraryListSchema,
    }),
  facets: () => request("GET", "/api/library/facets", { schema: LibraryFacetsSchema }),
  libraryItem: (itemId: string) =>
    request("GET", `/api/library/${id(itemId)}`, { schema: LibraryItemSchema }),
  reveal: (itemId: string) => request("POST", `/api/library/${id(itemId)}/reveal`),
  deleteItem: (itemId: string, deleteFile: boolean) =>
    request("DELETE", `/api/library/${id(itemId)}`, {
      query: { delete_file: deleteFile ? "true" : "false" },
    }),
  settings: () => request("GET", "/api/settings", { schema: SettingsSchema }),
  saveSettings: (settings: Settings) =>
    request("PUT", "/api/settings", { body: settings, schema: SettingsSchema }),
  system: () => request("GET", "/api/system", { schema: SystemInfoSchema }),
};
