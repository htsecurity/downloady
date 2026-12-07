import { detectPlatform, isAudioFirst, isMusicService, platformName } from "./platforms.ts";

// Same cases as tests/test_sources.py so the TS port stays in sync with sources.py.
test.each([
  ["https://www.youtube.com/watch?v=aqz-KE-bpKQ", "youtube"],
  ["https://youtu.be/aqz-KE-bpKQ", "youtube"],
  ["https://m.youtube.com/watch?v=x", "youtube"],
  ["https://music.youtube.com/watch?v=x", "youtube_music"],
  ["https://open.spotify.com/track/abc", "spotify"],
  ["https://open.spotify.com/intl-es/album/abc", "spotify"],
  ["https://www.deezer.com/en/track/3135556", "deezer"],
  ["https://link.deezer.com/s/abc", "deezer"],
  ["https://music.apple.com/us/album/x/1440857781", "apple_music"],
  ["https://soundcloud.com/forss/flickermood", "soundcloud"],
  ["https://artist.bandcamp.com/track/x", "bandcamp"],
  ["https://www.tiktok.com/@a/video/1", "tiktok"],
  ["https://x.com/a/status/1", "x"],
  ["https://twitter.com/a/status/1", "x"],
  ["https://www.instagram.com/p/abc/", "instagram"],
  ["https://archive.org/details/Popeye_forPresident", "archive"],
  ["https://example.com/video.mp4", "generic"],
  ["https://notyoutube.com/watch?v=1", "generic"],
  ["https://youtube.com.evil.example/watch", "generic"],
  ["not a url", "generic"],
])("detectPlatform(%s) -> %s", (url, key) => {
  expect(detectPlatform(url).key).toBe(key);
});

test("generic name is the bare host", () => {
  expect(detectPlatform("https://www.example.com/a")).toEqual({ key: "generic", name: "example.com" });
  expect(detectPlatform("not a url")).toEqual({ key: "generic", name: "Web" });
});

test("music flags", () => {
  expect(isMusicService("spotify")).toBe(true);
  expect(isMusicService("youtube")).toBe(false);
  expect(isAudioFirst("soundcloud")).toBe(true);
  expect(isAudioFirst("deezer")).toBe(true);
  expect(isAudioFirst("youtube")).toBe(false);
});

test("platformName for known and extractor keys", () => {
  expect(platformName("apple_music")).toBe("Apple Music");
  expect(platformName("nicovideo_live")).toBe("Nicovideo Live");
  expect(platformName("")).toBe("Web");
});
