import { renderTemplate, sanitizeComponent, validateTemplate } from "./templates.ts";

describe("sanitizeComponent (port of organizer.sanitize_component)", () => {
  test.each([
    ['AC/DC: "Live"?', "AC-DC - 'Live'"],
    ["  spaced   out.  ", "spaced out"],
    ["...", "_"],
    ["CON", "CON_"],
    ["nul.txt", "nul_.txt"],
    ["a<b>|c*", "a(b)-c"],
  ])("%s -> %s", (input, expected) => {
    expect(sanitizeComponent(input)).toBe(expected);
  });
});

describe("validateTemplate (port of PathTemplates._relative)", () => {
  test.each([
    ["Videos/{title}", null],
    ["", "empty"],
    ["/abs/{title}", "absolute"],
    ["C:/x", "absolute"],
    ["a/../b", "dots"],
    ["{bogus}", "unknown_field"],
    ["{title", "syntax"],
    ["{{literal}}", null],
  ])("%s -> %s", (template, expected) => {
    expect(validateTemplate(template)).toBe(expected);
  });
});

describe("renderTemplate", () => {
  test("music template with track prefix and album artist fallback", () => {
    const path = renderTemplate("Music/{album_artist}/{album}/{track_prefix}{title}", {
      title: "Lumen Drift",
      artist: "Aurora Static",
      album: "Night Signals",
      track_number: 7,
    });
    expect(path).toBe("Music/Aurora Static/Night Signals/07 - Lumen Drift");
  });

  test("missing fields use the organizer fallbacks", () => {
    expect(renderTemplate("{uploader}/{album}/{title} [{id}]", {})).toBe("Unknown/Singles/Untitled [noid]");
  });

  test("values are sanitised per segment", () => {
    expect(renderTemplate("Videos/{title}", { title: "a/b: c" })).toBe("Videos/a-b - c");
  });

  test("invalid templates render nothing", () => {
    expect(renderTemplate("../x", {})).toBeNull();
  });
});
