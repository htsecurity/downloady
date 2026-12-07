// Locale files must have the same keys, and every key the extension uses must exist.
import assert from "node:assert/strict";
import { readFile, readdir } from "node:fs/promises";
import { test } from "node:test";

const ROOT = new URL("../", import.meta.url);

/** @param {string} path */
async function readText(path) {
  return readFile(new URL(path, ROOT), "utf8");
}

/** @param {string} locale */
async function messages(locale) {
  return JSON.parse(await readText(`_locales/${locale}/messages.json`));
}

test("es and en locales have exactly the same keys", async () => {
  const es = Object.keys(await messages("es")).sort();
  const en = Object.keys(await messages("en")).sort();
  assert.deepEqual(en, es);
});

test("every message has a non-empty text and a valid key", async () => {
  for (const locale of ["es", "en"]) {
    for (const [key, value] of Object.entries(await messages(locale))) {
      assert.match(key, /^[A-Za-z0-9_]+$/, `${locale}:${key}`);
      assert.ok(value.message.trim().length > 0, `${locale}:${key} is empty`);
    }
  }
});

test("placeholders ($1, $2) match between locales", async () => {
  const es = await messages("es");
  const en = await messages("en");
  for (const key of Object.keys(es)) {
    const marks = (/** @type {string} */ text) => (text.match(/\$\d/g) ?? []).sort().join(",");
    assert.equal(marks(en[key].message), marks(es[key].message), key);
  }
});

test("the store description fits in 132 characters", async () => {
  for (const locale of ["es", "en"]) {
    const { extDescription } = await messages(locale);
    assert.ok(extDescription.message.length <= 132, locale);
  }
});

/** @returns {Promise<string[]>} */
async function sourceFiles() {
  const dirs = [".", "lib", "popup", "options"];
  const files = [];
  for (const dir of dirs) {
    for (const name of await readdir(new URL(`${dir}/`, ROOT))) {
      if (/\.(js|html|json)$/.test(name) && !name.endsWith(".config.js") && name !== "package.json" && name !== "tsconfig.json") {
        files.push(`${dir}/${name}`);
      }
    }
  }
  return files;
}

test("every referenced message key exists", async () => {
  // Arrange
  const known = new Set(Object.keys(await messages("es")));
  const patterns = [
    /__MSG_([A-Za-z0-9_]+)__/g,
    /data-i18n(?:-[a-z-]+)?="([A-Za-z0-9_]+)"/g,
    /\bt\("([A-Za-z0-9_]+)"/g,
    /labelKey: "([A-Za-z0-9_]+)"/g,
    /"((?:popup|status|apiError|badge|options|preset)[A-Z][A-Za-z0-9]*)"/g,
  ];
  const used = new Set();
  // Act
  for (const file of await sourceFiles()) {
    const text = await readText(file);
    for (const pattern of patterns) {
      for (const [, key] of text.matchAll(pattern)) used.add(key);
    }
  }
  // Assert
  assert.ok(used.size > 30, `found ${used.size} keys`);
  const missing = [...used].filter((key) => !known.has(key));
  assert.deepEqual(missing, []);
});
