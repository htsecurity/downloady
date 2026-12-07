import { ERROR_CODES, JOB_PHASES, JOB_STATUSES, MEDIA_KINDS, PRESETS } from "../api/schemas.ts";
import { ApiError } from "../api/client.ts";
import { en } from "./en.ts";
import { es } from "./es.ts";
import { apiErrorHint, apiErrorMessage, collectionLabel, platformLabel } from "./messages.ts";
import { hasKey, interpolate, makeTranslate, resolveLang } from "./translate.ts";

describe("dictionaries", () => {
  test("es and en have exactly the same keys", () => {
    expect(Object.keys(en).sort()).toEqual(Object.keys(es).sort());
  });

  test("no empty strings and the same placeholders in both languages", () => {
    const placeholders = (text: string) => (text.match(/\{\w+\}/g) ?? []).sort();
    for (const key of Object.keys(es) as (keyof typeof es)[]) {
      expect(es[key].trim(), key).not.toBe("");
      expect(en[key].trim(), key).not.toBe("");
      expect(placeholders(en[key]), key).toEqual(placeholders(es[key]));
    }
  });

  test("every server enum value has a translation", () => {
    for (const code of ERROR_CODES) {
      expect(hasKey(`error.${code}`)).toBe(true);
      expect(hasKey(`errorHint.${code}`)).toBe(true);
    }
    for (const value of PRESETS) expect(hasKey(`preset.${value}`)).toBe(true);
    for (const value of JOB_STATUSES) expect(hasKey(`status.${value}`)).toBe(true);
    for (const value of JOB_PHASES) expect(hasKey(`phase.${value}`)).toBe(true);
    for (const value of MEDIA_KINDS) expect(hasKey(`kind.${value}`)).toBe(true);
  });
});

describe("translate", () => {
  test("interpolates variables and leaves unknown ones", () => {
    expect(interpolate("{a} de {b} {c}", { a: 1, b: "x" })).toBe("1 de x {c}");
  });

  test("resolveLang honours the setting, then the browser language", () => {
    expect(resolveLang("en", "es-ES")).toBe("en");
    expect(resolveLang("auto", "es-MX")).toBe("es");
    expect(resolveLang("auto", "fr-FR")).toBe("en");
    expect(resolveLang(undefined, "es")).toBe("es");
  });

  test("bot_check hint points to browser cookies in Ajustes", () => {
    expect(makeTranslate("es")("errorHint.bot_check")).toContain("Ajustes → Cookies");
  });
});

describe("server value labels", () => {
  const t = makeTranslate("es");

  test("api errors map to translated text", () => {
    expect(apiErrorMessage(t, new ApiError(401, "invalid_token", "x"))).toBe(es["apiError.invalid_token"]);
    expect(apiErrorMessage(t, new ApiError(422, "drm", "x"))).toBe(es["error.drm"]);
    expect(apiErrorMessage(t, new ApiError(404, "nope", "x"))).toBe(es["apiError.not_found"]);
    expect(apiErrorMessage(t, new ApiError(500, "boom", "x"))).toContain("500");
    expect(apiErrorMessage(t, new Error("x"))).toBe(es["common.errorTitle"]);
    expect(apiErrorHint(t, new ApiError(422, "ffmpeg_missing", "x"))).toContain("brew install ffmpeg");
    expect(apiErrorHint(t, new Error("x"))).toBeNull();
  });

  test("collections and platforms", () => {
    expect(collectionLabel(t, "album")).toBe("Álbum");
    expect(collectionLabel(t, "mystery")).toBe("Colección");
    expect(platformLabel(t, "generic")).toBe("Web");
    expect(platformLabel(t, "spotify")).toBe("Spotify");
  });
});
