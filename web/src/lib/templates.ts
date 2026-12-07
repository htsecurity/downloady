/**
 * Port of the bits of organizer.py / models.PathTemplates needed for the live
 * example in Ajustes -> Organización. The server stays the source of truth.
 */

export const TEMPLATE_FIELDS = [
  "title",
  "id",
  "platform",
  "uploader",
  "artist",
  "album",
  "album_artist",
  "track_prefix",
  "year",
  "playlist",
] as const;

const FIELD_SET: ReadonlySet<string> = new Set(TEMPLATE_FIELDS);

const FORBIDDEN: readonly (readonly [string, string])[] = [
  ["/", "-"],
  ["\\", "-"],
  [":", " -"],
  ["*", ""],
  ["?", ""],
  ['"', "'"],
  ["<", "("],
  [">", ")"],
  ["|", "-"],
];
const RESERVED: ReadonlySet<string> = new Set([
  "CON",
  "PRN",
  "AUX",
  "NUL",
  ...Array.from({ length: 9 }, (_, i) => `COM${i + 1}`),
  ...Array.from({ length: 9 }, (_, i) => `LPT${i + 1}`),
]);
const FALLBACKS: Readonly<Record<string, string>> = {
  title: "Untitled",
  id: "noid",
  platform: "web",
  uploader: "Unknown",
  artist: "Unknown Artist",
  album: "Singles",
  year: "Unknown",
  playlist: "Playlist",
};

function stripTrailing(text: string): string {
  return text.replace(/[. ]+$/, "").trim();
}

export function sanitizeComponent(value: string, maxLen = 150): string {
  // eslint-disable-next-line no-control-regex
  let text = value.normalize("NFC").replace(/[\x00-\x1f\x7f]/g, " ");
  for (const [bad, good] of FORBIDDEN) text = text.split(bad).join(good);
  text = stripTrailing(text.replace(/\s+/g, " ").trim());
  if (!text || /^\.+$/.test(text)) return "_";
  const dot = text.indexOf(".");
  const stem = dot === -1 ? text : text.slice(0, dot);
  if (RESERVED.has(stem.toUpperCase())) text = `${stem}_${text.slice(stem.length)}`;
  if (text.length > maxLen) text = stripTrailing(text.slice(0, maxLen));
  return text || "_";
}

export type TemplateError = "empty" | "absolute" | "dots" | "too_long" | "unknown_field" | "syntax";

interface Token {
  literal: string;
  field: string | null;
}

function tokenize(template: string): Token[] | null {
  const tokens: Token[] = [];
  let literal = "";
  for (let i = 0; i < template.length; i += 1) {
    const char = template.charAt(i);
    const next = template.charAt(i + 1);
    if ((char === "{" && next === "{") || (char === "}" && next === "}")) {
      literal += char;
      i += 1;
    } else if (char === "{") {
      const end = template.indexOf("}", i);
      if (end === -1) return null;
      tokens.push({ literal, field: template.slice(i + 1, end) });
      literal = "";
      i = end;
    } else if (char === "}") {
      return null;
    } else {
      literal += char;
    }
  }
  tokens.push({ literal, field: null });
  return tokens;
}

/** Same rules as PathTemplates._relative; returns null when valid. */
export function validateTemplate(raw: string): TemplateError | null {
  const value = raw.trim();
  if (!value) return "empty";
  if (/^[/\\]/.test(value) || /^[A-Za-z]:/.test(value)) return "absolute";
  if (value.split(/[\\/]/).some((part) => part === "." || part === "..")) return "dots";
  if (value.length > 300) return "too_long";
  const tokens = tokenize(value);
  if (!tokens) return "syntax";
  for (const token of tokens) {
    if (token.field !== null && !FIELD_SET.has(token.field)) return "unknown_field";
  }
  return null;
}

export type TemplateFields = Partial<Record<string, string | number | null>>;

function fieldValues(fields: TemplateFields): Record<string, string> {
  const text = (key: string): string | null => {
    const raw = fields[key];
    if (raw == null) return null;
    const value = String(raw).trim();
    return value || null;
  };
  const values: Record<string, string> = {};
  for (const [key, fallback] of Object.entries(FALLBACKS)) {
    values[key] = sanitizeComponent(text(key) ?? fallback);
  }
  values.album_artist = sanitizeComponent(text("album_artist") ?? text("artist") ?? "Unknown Artist");
  const track = Number(fields.track_number);
  values.track_prefix = Number.isInteger(track) && track > 0 ? `${String(track).padStart(2, "0")} - ` : "";
  return values;
}

/** Renders a template into a relative path ("/" separated). Null if invalid. */
export function renderTemplate(template: string, fields: TemplateFields): string | null {
  if (validateTemplate(template)) return null;
  const values = fieldValues(fields);
  const segments = template
    .trim()
    .split(/[\\/]/)
    .filter((segment) => segment.trim());
  const rendered = segments.map((segment) => {
    const tokens = tokenize(segment) ?? [];
    const joined = tokens
      .map((token) => token.literal + (token.field === null ? "" : (values[token.field] ?? "")))
      .join("");
    return sanitizeComponent(joined);
  });
  return rendered.length ? rendered.join("/") : "_";
}
