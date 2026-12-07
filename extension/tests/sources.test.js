import assert from "node:assert/strict";
import { describe, test } from "node:test";

import { detectPlatform, isAudioFirst, isMusicService } from "../lib/sources.js";

describe("detectPlatform", () => {
  const cases = [
    ["https://music.youtube.com/watch?v=abc", "youtube_music", "YouTube Music"],
    ["https://www.youtube.com/watch?v=abc", "youtube", "YouTube"],
    ["https://youtu.be/abc", "youtube", "YouTube"],
    ["https://m.youtube.com/watch?v=abc", "youtube", "YouTube"],
    ["https://www.youtube-nocookie.com/embed/abc", "youtube", "YouTube"],
    ["https://open.spotify.com/track/abc", "spotify", "Spotify"],
    ["https://spotify.link/abc", "spotify", "Spotify"],
    ["https://www.deezer.com/track/1", "deezer", "Deezer"],
    ["https://dzr.page.link/abc", "deezer", "Deezer"],
    ["https://music.apple.com/es/album/x/1", "apple_music", "Apple Music"],
    ["https://soundcloud.com/artist/song", "soundcloud", "SoundCloud"],
    ["https://someartist.bandcamp.com/track/x", "bandcamp", "Bandcamp"],
    ["https://www.tiktok.com/@user/video/1", "tiktok", "TikTok"],
    ["https://x.com/user/status/1", "x", "X (Twitter)"],
    ["https://twitter.com/user/status/1", "x", "X (Twitter)"],
    ["https://fb.watch/abc", "facebook", "Facebook"],
    ["https://www.threads.com/@u/post/1", "threads", "Threads"],
    ["https://bsky.app/profile/u/post/1", "bluesky", "Bluesky"],
    ["https://old.reddit.com/r/x", "reddit", "Reddit"],
    ["https://vimeo.com/1", "vimeo", "Vimeo"],
    ["https://www.twitch.tv/videos/1", "twitch", "Twitch"],
    ["https://dai.ly/x1", "dailymotion", "Dailymotion"],
    ["https://pin.it/abc", "pinterest", "Pinterest"],
    ["https://b23.tv/abc", "bilibili", "Bilibili"],
    ["https://archive.org/details/x", "archive", "Internet Archive"],
    ["https://kick.com/x", "kick", "Kick"],
    ["https://rumble.com/x", "rumble", "Rumble"],
    ["HTTPS://WWW.YOUTUBE.COM./watch?v=abc", "youtube", "YouTube"],
  ];
  for (const [url, key, name] of cases) {
    test(`detects ${key} for ${url}`, () => {
      // Act
      const result = detectPlatform(url);
      // Assert
      assert.deepEqual(result, { key, name });
    });
  }

  test("does not match look-alike domains", () => {
    assert.deepEqual(detectPlatform("https://notyoutube.com/watch"), {
      key: "generic",
      name: "notyoutube.com",
    });
  });

  test("strips www. and m. for generic hosts", () => {
    assert.equal(detectPlatform("https://www.example.org/a").name, "example.org");
    assert.equal(detectPlatform("https://m.example.org/a").name, "example.org");
  });

  test("returns Web for invalid URLs", () => {
    assert.deepEqual(detectPlatform("not a url"), { key: "generic", name: "Web" });
    assert.deepEqual(detectPlatform(""), { key: "generic", name: "Web" });
  });
});

describe("music helpers", () => {
  test("music services are spotify, deezer and apple_music", () => {
    assert.equal(isMusicService("spotify"), true);
    assert.equal(isMusicService("deezer"), true);
    assert.equal(isMusicService("apple_music"), true);
    assert.equal(isMusicService("youtube"), false);
  });

  test("audio-first includes music services and audio platforms", () => {
    assert.equal(isAudioFirst("soundcloud"), true);
    assert.equal(isAudioFirst("spotify"), true);
    assert.equal(isAudioFirst("youtube"), false);
  });
});
