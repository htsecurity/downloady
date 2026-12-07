/**
 * Zod mirrors of src/downloady/models.py. Every API response is parsed with these
 * at the boundary; components only ever see the inferred types.
 */
import { z } from "zod";

export const PRESETS = ["auto", "video_best", "video_compat", "audio_best", "audio_mp3"] as const;
export const MEDIA_KINDS = ["video", "music", "audio", "image", "file"] as const;
export const JOB_STATUSES = ["queued", "running", "completed", "failed", "canceled", "skipped"] as const;
export const JOB_PHASES = [
  "resolving",
  "matching",
  "downloading",
  "processing",
  "waiting_children",
  "done",
] as const;
export const ERROR_CODES = [
  "unsupported_url",
  "invalid_url",
  "bot_check",
  "login_required",
  "geo_blocked",
  "unavailable",
  "drm",
  "no_match",
  "live_not_supported",
  "ffmpeg_missing",
  "network",
  "rate_limited",
  "disk",
  "canceled",
  "unknown",
] as const;
export const ALLOWED_HEIGHTS = [2160, 1440, 1080, 720, 480, 360] as const;
export const COOKIE_BROWSERS = [
  "none",
  "chrome",
  "firefox",
  "safari",
  "edge",
  "brave",
  "chromium",
  "opera",
  "vivaldi",
] as const;
export const SPONSORBLOCK_MODES = ["off", "mark", "remove"] as const;
export const VIDEO_CONTAINERS = ["auto", "mp4", "mkv"] as const;
export const MUSIC_FORMATS = ["original", "mp3"] as const;
export const LANGUAGES = ["auto", "es", "en"] as const;
export const COLLECTION_TYPES = ["playlist", "album", "channel", "artist", "other"] as const;
export const ACTIVE_STATUSES: ReadonlySet<JobStatus> = new Set<JobStatus>(["queued", "running"]);

export const PresetSchema = z.enum(PRESETS);
export const MediaKindSchema = z.enum(MEDIA_KINDS);
export const JobStatusSchema = z.enum(JOB_STATUSES);
export const JobPhaseSchema = z.enum(JOB_PHASES);
export const ErrorCodeSchema = z.enum(ERROR_CODES);
export const HeightSchema = z.literal(ALLOWED_HEIGHTS);
const SponsorBlockSchema = z.enum(SPONSORBLOCK_MODES);
const DateTimeSchema = z.iso.datetime({ offset: true, local: true });
const LANG_RE = /^[a-z]{2,3}(-[A-Za-z0-9]{2,8})?$/;

export const PathTemplatesSchema = z.object({
  video: z.string(),
  music: z.string(),
  audio: z.string(),
  image: z.string(),
  file: z.string(),
});

export const SettingsSchema = z.object({
  download_dir: z.string().min(1),
  concurrency: z.number().int().min(1).max(8),
  default_preset: PresetSchema,
  max_height: HeightSchema.nullable(),
  video_container: z.enum(VIDEO_CONTAINERS),
  music_format: z.enum(MUSIC_FORMATS),
  subtitles: z.boolean(),
  subtitle_langs: z.array(z.string().regex(LANG_RE)).max(10),
  sponsorblock: SponsorBlockSchema,
  cookies_from_browser: z.enum(COOKIE_BROWSERS),
  cookies_file: z.string().nullable().default(null),
  lyrics: z.boolean(),
  playlist_m3u: z.boolean(),
  skip_existing: z.boolean(),
  language: z.enum(LANGUAGES),
  templates: PathTemplatesSchema,
});

export const JobOptionsSchema = z.object({
  max_height: HeightSchema.nullable().optional(),
  subtitles: z.boolean().nullable().optional(),
  sponsorblock: SponsorBlockSchema.nullable().optional(),
});

export const TrackMetaSchema = z.object({
  title: z.string(),
  artists: z.array(z.string()).min(1),
  album: z.string().nullable().optional(),
  album_artists: z.array(z.string()).default([]),
  track_number: z.number().int().nullable().optional(),
  track_total: z.number().int().nullable().optional(),
  disc_number: z.number().int().nullable().optional(),
  release_date: z.string().nullable().optional(),
  duration: z.number().nullable().optional(),
  isrc: z.string().nullable().optional(),
  explicit: z.boolean().default(false),
  cover_url: z.string().nullable().optional(),
  source: z.string(),
  source_id: z.string(),
  source_url: z.string(),
});

export const EntryMetaSchema = z.object({
  url: z.string(),
  media_id: z.string().nullable().optional(),
  title: z.string().nullable().optional(),
  artist: z.string().nullable().optional(),
  duration: z.number().nullable().optional(),
  thumbnail: z.string().nullable().optional(),
  track: TrackMetaSchema.nullable().optional(),
});

export const InspectResultSchema = z.object({
  url: z.string(),
  platform: z.string(),
  platform_name: z.string(),
  engine: z.string(),
  kind: MediaKindSchema,
  is_collection: z.boolean().default(false),
  collection_type: z.enum(COLLECTION_TYPES).nullable().optional(),
  media_id: z.string().nullable().optional(),
  title: z.string().nullable().optional(),
  uploader: z.string().nullable().optional(),
  thumbnail: z.string().nullable().optional(),
  duration: z.number().nullable().optional(),
  is_live: z.boolean().default(false),
  entry_count: z.number().int().nullable().optional(),
  entries: z.array(EntryMetaSchema).default([]),
  truncated: z.boolean().default(false),
  available_heights: z.array(z.number().int()).default([]),
  track: TrackMetaSchema.nullable().optional(),
  suggested_preset: PresetSchema.default("video_best"),
  warnings: z.array(z.string()).default([]),
});

export const JobSchema = z.object({
  id: z.string(),
  parent_id: z.string().nullable().optional(),
  url: z.string(),
  platform: z.string().default("generic"),
  engine: z.string().nullable().optional(),
  preset: PresetSchema.default("auto"),
  options: JobOptionsSchema.default({}),
  status: JobStatusSchema,
  phase: JobPhaseSchema.nullable().optional(),
  title: z.string().nullable().optional(),
  thumbnail: z.string().nullable().optional(),
  kind: MediaKindSchema.nullable().optional(),
  progress: z.number().min(0).max(1).default(0),
  downloaded_bytes: z.number().int().nullable().optional(),
  total_bytes: z.number().int().nullable().optional(),
  speed: z.number().nullable().optional(),
  eta: z.number().int().nullable().optional(),
  error: z.string().nullable().optional(),
  error_code: ErrorCodeSchema.nullable().optional(),
  matched_url: z.string().nullable().optional(),
  is_collection: z.boolean().default(false),
  collection_type: z.string().nullable().optional(),
  children_total: z.number().int().default(0),
  children_done: z.number().int().default(0),
  children_failed: z.number().int().default(0),
  truncated: z.boolean().default(false),
  library_item_ids: z.array(z.string()).default([]),
  entry: EntryMetaSchema.nullable().optional(),
  created_at: DateTimeSchema,
  updated_at: DateTimeSchema,
  finished_at: DateTimeSchema.nullable().optional(),
});

export const JobListSchema = z.object({ items: z.array(JobSchema), total: z.number().int() });
export const CreatedJobsSchema = JobListSchema;

export const LibraryItemSchema = z.object({
  id: z.string(),
  job_id: z.string().nullable().optional(),
  kind: MediaKindSchema,
  file_path: z.string(),
  title: z.string(),
  platform: z.string(),
  source_url: z.string(),
  media_id: z.string().nullable().optional(),
  matched_url: z.string().nullable().optional(),
  artist: z.string().nullable().optional(),
  album: z.string().nullable().optional(),
  album_artist: z.string().nullable().optional(),
  track_number: z.number().int().nullable().optional(),
  release_year: z.number().int().nullable().optional(),
  uploader: z.string().nullable().optional(),
  duration: z.number().nullable().optional(),
  width: z.number().int().nullable().optional(),
  height: z.number().int().nullable().optional(),
  vcodec: z.string().nullable().optional(),
  acodec: z.string().nullable().optional(),
  thumbnail_path: z.string().nullable().optional(),
  file_size: z.number().int().default(0),
  ext: z.string().default(""),
  missing: z.boolean().default(false),
  created_at: DateTimeSchema,
});

export const LibraryListSchema = z.object({
  items: z.array(LibraryItemSchema),
  total: z.number().int(),
});

export const LibraryFacetsSchema = z.object({
  kinds: z.record(z.string(), z.number().int()),
  platforms: z.record(z.string(), z.number().int()),
  total_items: z.number().int(),
  total_size: z.number().int(),
});

export const ToolStatusSchema = z.object({
  name: z.string(),
  found: z.boolean(),
  version: z.string().nullable().optional(),
  path: z.string().nullable().optional(),
  note: z.string().nullable().optional(),
});

export const SystemInfoSchema = z.object({
  version: z.string(),
  python: z.string(),
  platform: z.string(),
  yt_dlp: ToolStatusSchema,
  ffmpeg: ToolStatusSchema,
  ffprobe: ToolStatusSchema,
  js_runtime: ToolStatusSchema,
  gallery_dl: ToolStatusSchema,
  download_dir: z.string(),
  download_dir_writable: z.boolean(),
  can_reveal: z.boolean(),
  latest_yt_dlp: z.string().nullable().optional(),
});

export const HealthSchema = z.object({ app: z.literal("downloady"), version: z.string() });
export const ClearResultSchema = z.object({ removed: z.number().int() });

export const JobRemovedEventSchema = z.object({ id: z.string() });
export const LibraryEventSchema = z.object({
  action: z.enum(["added", "removed", "updated"]),
  item: LibraryItemSchema,
});

export type Preset = z.infer<typeof PresetSchema>;
export type MediaKind = z.infer<typeof MediaKindSchema>;
export type JobStatus = z.infer<typeof JobStatusSchema>;
export type JobPhase = z.infer<typeof JobPhaseSchema>;
export type ErrorCode = z.infer<typeof ErrorCodeSchema>;
export type Height = z.infer<typeof HeightSchema>;
export type Settings = z.infer<typeof SettingsSchema>;
export type PathTemplates = z.infer<typeof PathTemplatesSchema>;
export type JobOptions = z.infer<typeof JobOptionsSchema>;
export type TrackMeta = z.infer<typeof TrackMetaSchema>;
export type EntryMeta = z.infer<typeof EntryMetaSchema>;
export type InspectResult = z.infer<typeof InspectResultSchema>;
export type Job = z.infer<typeof JobSchema>;
export type JobList = z.infer<typeof JobListSchema>;
export type LibraryItem = z.infer<typeof LibraryItemSchema>;
export type LibraryList = z.infer<typeof LibraryListSchema>;
export type LibraryFacets = z.infer<typeof LibraryFacetsSchema>;
export type ToolStatus = z.infer<typeof ToolStatusSchema>;
export type SystemInfo = z.infer<typeof SystemInfoSchema>;
export type Health = z.infer<typeof HealthSchema>;
export type LibraryEvent = z.infer<typeof LibraryEventSchema>;

export interface CreateJobsRequest {
  urls: string[];
  /** Omitted or null: the server uses Settings.default_preset. */
  preset?: Preset | null;
  options: JobOptions;
}
