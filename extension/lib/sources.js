// Port of src/downloady/sources.py: recognise where a URL comes from.
// Keep the table order in sync with the Python module ("music.youtube.com" before "youtube.com").

/** @typedef {{ key: string, name: string }} PlatformInfo */

/** @type {ReadonlyArray<readonly [string, string, ReadonlyArray<string>]>} */
const PLATFORMS = Object.freeze([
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
]);

/** Music services whose audio is DRM-protected: the server matches the song on YouTube Music. */
export const MUSIC_SERVICES = Object.freeze(new Set(["spotify", "deezer", "apple_music"]));
/** Platforms where AUTO means "audio, organised as music". */
export const AUDIO_FIRST = Object.freeze(
  new Set(["youtube_music", "soundcloud", "bandcamp", "mixcloud", "audiomack"]),
);

/**
 * @param {string} url
 * @returns {string} lower-case host without a trailing dot, or "" when the URL is invalid
 */
function hostOf(url) {
  try {
    return new URL(url.trim()).hostname.toLowerCase().replace(/\.+$/, "");
  } catch {
    return "";
  }
}

/**
 * @param {string} host
 * @param {string} domain
 */
function matches(host, domain) {
  return host === domain || host.endsWith(`.${domain}`);
}

/**
 * @param {string} url
 * @returns {PlatformInfo} unknown sites are `{ key: "generic", name: <host> }`
 */
export function detectPlatform(url) {
  const host = hostOf(url);
  if (!host) return { key: "generic", name: "Web" };
  for (const [key, name, domains] of PLATFORMS) {
    if (domains.some((domain) => matches(host, domain))) return { key, name };
  }
  const bare = host.replace(/^www\./, "").replace(/^m\./, "");
  return { key: "generic", name: bare || "Web" };
}

/** @param {string} platform */
export function isMusicService(platform) {
  return MUSIC_SERVICES.has(platform);
}

/** @param {string} platform */
export function isAudioFirst(platform) {
  return AUDIO_FIRST.has(platform) || MUSIC_SERVICES.has(platform);
}
