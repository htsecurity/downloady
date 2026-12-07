import { libraryFileUrl, libraryThumbnailUrl, readToken, resetTokenCache, withToken } from "./token.ts";

afterEach(() => {
  document.head.innerHTML = "";
  resetTokenCache();
});

test("readToken takes the first non-empty meta tag", () => {
  document.head.innerHTML = '<meta name="downloady-token" content="  "><meta name="downloady-token" content="abc">';
  expect(readToken()).toBe("abc");
});

test("readToken returns null when there is no token", () => {
  expect(readToken()).toBeNull();
});

test("media URLs carry the token as a query param", () => {
  document.head.innerHTML = '<meta name="downloady-token" content="t0k">';
  resetTokenCache();
  expect(withToken("/api/events")).toBe("/api/events?token=t0k");
  expect(libraryFileUrl("a b", true)).toBe("/api/library/a%20b/file?download=1&token=t0k");
  expect(libraryThumbnailUrl("x")).toBe("/api/library/x/thumbnail?token=t0k");
});
