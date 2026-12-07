import { formatBytes, formatDateTime, formatDuration, formatEta, formatPercent, formatRelative, formatSpeed } from "./format.ts";

describe("formatBytes", () => {
  test.each([
    [0, "0 B"],
    [512, "512 B"],
    [1536, "1,5 KB"],
    [1048576, "1 MB"],
    [838860800, "800 MB"],
    [5 * 1024 ** 4, "5 TB"],
  ])("%d bytes -> %s (es-ES)", (bytes, expected) => {
    expect(formatBytes(bytes, "es-ES")).toBe(expected);
  });

  test("uses the locale decimal separator", () => {
    expect(formatBytes(1536, "en-GB")).toBe("1.5 KB");
  });

  test("empty for missing or invalid values", () => {
    expect(formatBytes(null)).toBe("");
    expect(formatBytes(-1)).toBe("");
    expect(formatBytes(Number.NaN)).toBe("");
  });
});

test("formatSpeed appends /s and hides zero", () => {
  expect(formatSpeed(5452595, "es-ES")).toBe("5,2 MB/s");
  expect(formatSpeed(0)).toBe("");
  expect(formatSpeed(undefined)).toBe("");
});

test.each([
  [5, "0:05"],
  [187, "3:07"],
  [3723, "1:02:03"],
  [596.4, "9:56"],
])("formatDuration(%d) -> %s", (seconds, expected) => {
  expect(formatDuration(seconds)).toBe(expected);
});

test("formatDuration empty for null", () => {
  expect(formatDuration(null)).toBe("");
});

test.each([
  [45, "45 s"],
  [65, "1 min 05 s"],
  [3720, "1 h 02 min"],
])("formatEta(%d) -> %s", (seconds, expected) => {
  expect(formatEta(seconds)).toBe(expected);
});

test("formatEta empty for missing values", () => {
  expect(formatEta(null)).toBe("");
  expect(formatEta(-3)).toBe("");
});

test("formatPercent clamps", () => {
  expect(formatPercent(0.42, "en-GB")).toBe("42%");
  expect(formatPercent(2, "en-GB")).toBe("100%");
});

test("formatRelative and formatDateTime", () => {
  const now = Date.parse("2026-12-07T12:00:00Z");
  expect(formatRelative("2026-12-07T11:55:00Z", now, "en-GB")).toBe("5 minutes ago");
  expect(formatRelative("garbage", now)).toBe("");
  expect(formatDateTime("2026-12-07T11:55:00Z", "en-GB")).toContain("2026");
  expect(formatDateTime("garbage")).toBe("");
});
