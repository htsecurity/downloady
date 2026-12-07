import {
  keepPreviousData,
  useInfiniteQuery,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { applySettings, queryKeys, removeJob, upsertJob } from "./cache.ts";
import { api, LIBRARY_PAGE_SIZE, type JobsFilter, type LibraryQuery } from "./endpoints.ts";
import type { CreateJobsRequest, Job, Settings } from "./schemas.ts";

const HEALTH_INTERVAL_MS = 30_000;
const INSPECT_STALE_MS = 5 * 60_000;

export function useJobs(
  status: JobsFilter,
  parentId: string | null = null,
  options: { enabled?: boolean; limit?: number } = {},
) {
  const { enabled = true, limit = 100 } = options;
  return useQuery({
    queryKey: queryKeys.jobs(status, parentId),
    queryFn: () => api.listJobs({ status, parentId, limit }),
    enabled,
  });
}

export function useSettings() {
  return useQuery({ queryKey: queryKeys.settings, queryFn: api.settings, staleTime: Infinity });
}

export function useSystem() {
  return useQuery({ queryKey: queryKeys.system, queryFn: api.system, staleTime: 60_000 });
}

export function useHealth() {
  return useQuery({
    queryKey: queryKeys.health,
    queryFn: api.health,
    refetchInterval: HEALTH_INTERVAL_MS,
    retry: false,
  });
}

export function useFacets() {
  return useQuery({ queryKey: queryKeys.facets, queryFn: api.facets });
}

export function useLibrary(query: LibraryQuery) {
  return useInfiniteQuery({
    queryKey: [...queryKeys.libraryRoot, query],
    queryFn: ({ pageParam }) => api.listLibrary(query, pageParam),
    initialPageParam: 0,
    getNextPageParam: (last, pages) => {
      const loaded = pages.reduce((sum, page) => sum + page.items.length, 0);
      return loaded < last.total && last.items.length === LIBRARY_PAGE_SIZE ? loaded : undefined;
    },
    placeholderData: keepPreviousData,
  });
}

export function useLibraryItem(id: string | null) {
  return useQuery({
    queryKey: queryKeys.libraryItem(id ?? ""),
    queryFn: () => api.libraryItem(id ?? ""),
    enabled: id !== null,
  });
}

export function useInspect(url: string | null) {
  return useQuery({
    queryKey: queryKeys.inspect(url ?? ""),
    queryFn: ({ signal }) => api.inspect(url ?? "", signal),
    enabled: url !== null,
    staleTime: INSPECT_STALE_MS,
    retry: false,
  });
}

export function useCreateJobs() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: CreateJobsRequest) => api.createJobs(body),
    onSuccess: (created) => {
      for (const job of created.items) upsertJob(client, job);
    },
  });
}

export type JobAction = "cancel" | "retry" | "remove";

export function useJobAction() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async ({ job, action }: { job: Job; action: JobAction }) => {
      if (action === "remove") {
        await api.removeJob(job.id);
        return null;
      }
      return action === "cancel" ? api.cancelJob(job.id) : api.retryJob(job.id);
    },
    onSuccess: (updated, { job }) => {
      if (updated) upsertJob(client, updated);
      else removeJob(client, job.id);
    },
  });
}

export function useClearFinished() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: api.clearFinished,
    onSuccess: () => client.invalidateQueries({ queryKey: queryKeys.jobsRoot }),
  });
}

export function useSaveSettings() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (settings: Settings) => api.saveSettings(settings),
    onSuccess: (saved) => {
      applySettings(client, saved);
      void client.invalidateQueries({ queryKey: queryKeys.system });
    },
  });
}

export function useDeleteItem() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ id, deleteFile }: { id: string; deleteFile: boolean }) =>
      api.deleteItem(id, deleteFile),
    onSuccess: (_data, { id }) => {
      client.removeQueries({ queryKey: queryKeys.libraryItem(id), type: "inactive" });
      void client.invalidateQueries({ queryKey: queryKeys.libraryRoot });
      void client.invalidateQueries({ queryKey: queryKeys.facets });
    },
  });
}

export function useReveal() {
  return useMutation({ mutationFn: (id: string) => api.reveal(id) });
}
