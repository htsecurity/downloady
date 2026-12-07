// The JS host table must stay a faithful port of src/downloady/sources.py.
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { test } from "node:test";

import { detectPlatform } from "../lib/sources.js";

const PY_SOURCES = new URL("../../src/downloady/sources.py", import.meta.url);

test("every domain in sources.py maps to the same platform in sources.js", async () => {
  // Arrange
  const python = await readFile(PY_SOURCES, "utf8");
  const rows = [...python.matchAll(/\("([a-z_]+)", "([^"]+)", \(([^)]*)\)\)/g)];
  assert.ok(rows.length >= 20, "parsed the Python platform table");
  for (const [, key, name, domainList] of rows) {
    for (const [, domain] of domainList.matchAll(/"([^"]+)"/g)) {
      // Act
      const result = detectPlatform(`https://${domain}/x`);
      // Assert
      assert.deepEqual(result, { key, name }, domain);
    }
  }
});
