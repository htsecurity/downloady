import {
  InspectResultSchema,
  JobListSchema,
  JobSchema,
  LibraryFacetsSchema,
  LibraryListSchema,
  SettingsSchema,
  SystemInfoSchema,
} from "./schemas.ts";
import {
  sampleFacets,
  sampleInspect,
  sampleJob,
  sampleLibraryItem,
  sampleSettings,
  sampleSystem,
} from "../test/fixtures/samples.ts";

describe("API schemas accept payloads shaped like models.py", () => {
  test("Job and JobList", () => {
    const parsed = JobListSchema.parse({ items: [sampleJob], total: 1 });
    expect(parsed.items[0]?.status).toBe("running");
  });

  test("Job with naive datetimes and missing optional fields falls back to model defaults", () => {
    const job = JobSchema.parse({
      id: "j",
      url: "https://example.com",
      status: "queued",
      created_at: "2026-12-07T11:22:33",
      updated_at: "2026-12-07T11:22:33+00:00",
    });
    expect(job.platform).toBe("generic");
    expect(job.preset).toBe("auto");
    expect(job.library_item_ids).toEqual([]);
  });

  test("LibraryList, facets, settings, inspect and system", () => {
    expect(LibraryListSchema.parse({ items: [sampleLibraryItem], total: 1 }).items[0]?.kind).toBe("music");
    expect(LibraryFacetsSchema.parse(sampleFacets).kinds.video).toBe(4);
    expect(SettingsSchema.parse(sampleSettings).templates.file).toBe("Files");
    expect(InspectResultSchema.parse(sampleInspect).entries[0]?.track?.artists).toEqual(["Aurora Static"]);
    expect(SystemInfoSchema.parse(sampleSystem).ffmpeg.found).toBe(false);
  });
});

describe("API schemas reject bad data", () => {
  test.each([
    ["unknown status", { ...sampleJob, status: "paused" }],
    ["progress above 1", { ...sampleJob, progress: 1.5 }],
    ["unknown error code", { ...sampleJob, error_code: "exploded" }],
    ["invalid datetime", { ...sampleJob, created_at: "yesterday" }],
    ["missing id", { ...sampleJob, id: undefined }],
  ])("Job with %s", (_label, payload) => {
    expect(JobSchema.safeParse(payload).success).toBe(false);
  });

  test.each([
    ["disallowed max_height", { ...sampleSettings, max_height: 1000 }],
    ["concurrency out of range", { ...sampleSettings, concurrency: 9 }],
    ["bad subtitle language", { ...sampleSettings, subtitle_langs: ["Spanish"] }],
    ["unknown browser", { ...sampleSettings, cookies_from_browser: "netscape" }],
  ])("Settings with %s", (_label, payload) => {
    expect(SettingsSchema.safeParse(payload).success).toBe(false);
  });

  test("library item with unknown kind", () => {
    expect(LibraryListSchema.safeParse({ items: [{ ...sampleLibraryItem, kind: "hologram" }], total: 1 }).success).toBe(false);
  });
});
