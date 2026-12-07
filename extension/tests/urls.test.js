import assert from "node:assert/strict";
import { describe, test } from "node:test";

import { isHttpUrl, normalizeServerUrl, originOf, pickMenuUrl } from "../lib/urls.js";

describe("pickMenuUrl", () => {
  test("prefers the link URL", () => {
    const info = {
      linkUrl: "https://example.org/video",
      srcUrl: "https://cdn.example.org/a.mp4",
      pageUrl: "https://example.org/",
    };
    assert.equal(pickMenuUrl(info), "https://example.org/video");
  });

  test("uses the media source when there is no link", () => {
    const info = { srcUrl: "https://cdn.example.org/a.jpg", pageUrl: "https://example.org/" };
    assert.equal(pickMenuUrl(info), "https://cdn.example.org/a.jpg");
  });

  test("skips blob: and data: sources and falls back to the page", () => {
    assert.equal(
      pickMenuUrl({ srcUrl: "blob:https://www.youtube.com/1234", pageUrl: "https://youtube.com/watch?v=1" }),
      "https://youtube.com/watch?v=1",
    );
    assert.equal(
      pickMenuUrl({ srcUrl: "data:image/png;base64,AAAA", pageUrl: "https://example.org/p" }),
      "https://example.org/p",
    );
  });

  test("skips javascript: links", () => {
    const info = { linkUrl: "javascript:void(0)", pageUrl: "https://example.org/p" };
    assert.equal(pickMenuUrl(info), "https://example.org/p");
  });

  test("returns null when nothing is downloadable", () => {
    assert.equal(pickMenuUrl({ pageUrl: "chrome://extensions/" }), null);
    assert.equal(pickMenuUrl({}), null);
  });
});

describe("isHttpUrl", () => {
  test("accepts http and https only", () => {
    assert.equal(isHttpUrl("http://a.example/"), true);
    assert.equal(isHttpUrl("https://a.example/"), true);
    assert.equal(isHttpUrl("ftp://a.example/"), false);
    assert.equal(isHttpUrl("about:blank"), false);
    assert.equal(isHttpUrl(""), false);
    assert.equal(isHttpUrl(undefined), false);
    assert.equal(isHttpUrl(42), false);
  });
});

describe("normalizeServerUrl", () => {
  test("accepts loopback http origins and drops the trailing slash", () => {
    assert.equal(normalizeServerUrl("http://127.0.0.1:9797"), "http://127.0.0.1:9797");
    assert.equal(normalizeServerUrl(" http://localhost:8080/ "), "http://localhost:8080");
    assert.equal(normalizeServerUrl("http://127.0.0.1:09797"), "http://127.0.0.1:9797");
  });

  test("rejects other hosts, schemes, paths and bad ports", () => {
    for (const value of [
      "https://127.0.0.1:9797",
      "http://192.168.1.10:9797",
      "http://127.0.0.1",
      "http://127.0.0.1:0",
      "http://127.0.0.1:70000",
      "http://127.0.0.1:9797/api",
      "http://evil.example:9797",
      "http://localhost.evil.example:9797",
      "",
    ]) {
      assert.equal(normalizeServerUrl(value), null, value);
    }
  });
});

describe("originOf", () => {
  test("returns the origin or an empty string", () => {
    assert.equal(originOf("http://127.0.0.1:9797/queue"), "http://127.0.0.1:9797");
    assert.equal(originOf("nope"), "");
  });
});
