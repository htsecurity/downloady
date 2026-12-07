/**
 * Port of src/downloady/sources.py: recognise where a URL comes from.
 * Keep the table in the same order as the Python one (first match wins).
 */

export interface PlatformInfo {
  key: string;
  name: string;
}

const PLATFORMS: readonly (readonly [string, string, readonly string[]])[] = [
  ["youtube_music", "YouTube Music", ["music.youtube.com"]],
  ["youtube", "YouTube", ["youtube.com", "youtu.be", "youtube-nocookie.com"]],
  ["spotify", "Spotify", ["open.spotify.com", "play.spotify.com", "spotify.link"]],
  ["deezer", "Deezer", ["deezer.com", "link.deezer.com", "deezer.page.link", "dzr.page.link"]],
  ["apple_music", "Apple Music", ["music.apple.com", "itunes.apple.com"]],
  ["soundcloud", "SoundCloud", ["soundcloud.com", "snd.sc"]],
  ["bandcamp", "Bandcamp", ["bandcamp.com"]],
  ["mixcloud", "Mixcloud", ["mixcloud.com"]],
  ["audiomack", "Audiomack", ["audiomack.com"]],
  ["tiktok", "TikTok", ["tiktok.com"]],
  ["instagram", "Instagram", ["instagram.com"]],
  ["x", "X (Twitter)", ["twitter.com", "x.com"]],
  ["facebook", "Facebook", ["facebook.com", "fb.watch"]],
  ["threads", "Threads", ["threads.net", "threads.com"]],
  ["bluesky", "Bluesky", ["bsky.app"]],
  ["reddit", "Reddit", ["reddit.com", "redd.it"]],
  ["vimeo", "Vimeo", ["vimeo.com"]],
  ["twitch", "Twitch", ["twitch.tv"]],
  ["dailymotion", "Dailymotion", ["dailymotion.com", "dai.ly"]],
  ["pinterest", "Pinterest", ["pinterest.com", "pin.it"]],
  ["tumblr", "Tumblr", ["tumblr.com"]],
  ["bilibili", "Bilibili", ["bilibili.com", "b23.tv"]],
  ["archive", "Internet Archive", ["archive.org"]],
  ["kick", "Kick", ["kick.com"]],
  ["rumble", "Rumble", ["rumble.com"]],
];

export const MUSIC_SERVICES: ReadonlySet<string> = new Set(["spotify", "deezer", "apple_music"]);
const AUDIO_FIRST: ReadonlySet<string> = new Set([
  "youtube_music",
  "soundcloud",
  "bandcamp",
  "mixcloud",
  "audiomack",
]);

const NAMES: ReadonlyMap<string, string> = new Map(PLATFORMS.map(([key, name]) => [key, name]));

/** Platform names shown in the "supported sites" row, in table order. */
export const KNOWN_PLATFORM_NAMES: readonly string[] = PLATFORMS.map(([, name]) => name);

function hostOf(url: string): string {
  try {
    return new URL(url.trim()).hostname.toLowerCase().replace(/\.$/, "");
  } catch {
    return "";
  }
}

function matches(host: string, domain: string): boolean {
  return host === domain || host.endsWith(`.${domain}`);
}

/** `{key, name}`; unknown sites are `{key: "generic", name: <bare host>}`. */
export function detectPlatform(url: string): PlatformInfo {
  const host = hostOf(url);
  if (!host) return { key: "generic", name: "Web" };
  for (const [key, name, domains] of PLATFORMS) {
    if (domains.some((domain) => matches(host, domain))) return { key, name };
  }
  const bare = host.replace(/^www\./, "").replace(/^m\./, "");
  return { key: "generic", name: bare || "Web" };
}

export function isMusicService(platform: string): boolean {
  return MUSIC_SERVICES.has(platform);
}

export function isAudioFirst(platform: string): boolean {
  return AUDIO_FIRST.has(platform) || MUSIC_SERVICES.has(platform);
}

/** Human name for a platform key coming from the server (jobs, library, facets). */
export function platformName(key: string): string {
  const known = NAMES.get(key);
  if (known) return known;
  if (!key) return "Web";
  return key
    .split(/[_-]/)
    .filter(Boolean)
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join(" ");
}
