import { isValidUrl, linksFromTransfer, parseLinks } from "./urls.ts";

test("parseLinks reads one link per line, de-duplicates and counts lines without links", () => {
  const result = parseLinks("https://a.example/1\n\n https://a.example/1 ftp://x\nnot a link\nmira esto http://b.example");
  expect(result.valid).toEqual(["https://a.example/1", "http://b.example"]);
  expect(result.invalid).toEqual(["not a link"]);
});

test("isValidUrl mirrors the server rule", () => {
  expect(isValidUrl("https://youtu.be/x")).toBe(true);
  expect(isValidUrl("https://")).toBe(false);
  expect(isValidUrl(`https://a.example/${"x".repeat(5000)}`)).toBe(false);
});

test("linksFromTransfer skips uri-list comments", () => {
  expect(linksFromTransfer("# comment\r\nhttps://a.example\n")).toEqual(["https://a.example"]);
});
