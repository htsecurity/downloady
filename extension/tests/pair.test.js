// content/pair.js is a classic content script: run its source in a vm context with a fake
// document, MutationObserver and chrome.runtime.
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { describe, test } from "node:test";
import vm from "node:vm";

const SOURCE = await readFile(new URL("../content/pair.js", import.meta.url), "utf8");

/** A page whose head may gain <meta name="downloady-token"> later. */
function harness(initialToken = "") {
  let token = initialToken;
  /** @type {unknown[]} */
  const sent = [];
  /** @type {{ callback: () => void, connected: boolean, target?: unknown, options: unknown }[]} */
  const observers = [];

  const meta = { getAttribute: (/** @type {string} */ name) => (name === "content" ? token : null) };
  const context = vm.createContext({
    document: {
      documentElement: { kind: "html" },
      head: { kind: "head" },
      querySelector: (/** @type {string} */ selector) =>
        selector === 'meta[name="downloady-token"]' && token ? meta : null,
    },
    MutationObserver: class {
      /** @param {() => void} callback */
      constructor(callback) {
        this.record = { callback, connected: false, target: undefined, options: null };
        observers.push(this.record);
      }
      /** @param {unknown} target @param {unknown} options */
      observe(target, options) {
        this.record.connected = true;
        this.record.target = target;
        this.record.options = options;
      }
      disconnect() {
        this.record.connected = false;
      }
    },
    setTimeout: () => assert.fail("pair.js must not use timers"),
    console,
    chrome: { runtime: { sendMessage: async (/** @type {unknown} */ msg) => sent.push(msg) } },
  });
  vm.runInContext(SOURCE, context);

  return {
    sent,
    observers,
    /** Simulates the UI adding (or changing) the meta tag. */
    setMeta(/** @type {string} */ value) {
      token = value;
      for (const observer of observers) if (observer.connected) observer.callback();
    },
  };
}

const PAIR = (/** @type {string} */ token) => ({ type: "downloady:pair", token });

describe("content/pair.js", () => {
  test("sends right away when the tag is already there, and keeps watching", async () => {
    const page = harness("  tok-1 ");
    await Promise.resolve();
    assert.deepEqual(JSON.parse(JSON.stringify(page.sent)), [PAIR("tok-1")]);
    assert.equal(page.observers.length, 1);
    assert.equal(page.observers[0]?.connected, true);
  });

  test("waits for the UI to add the tag and watches only <head>", async () => {
    const page = harness();
    assert.deepEqual(page.sent, []);
    assert.equal(page.observers.length, 1);
    const options = /** @type {Record<string, unknown>} */ (page.observers[0]?.options);
    assert.equal(options.childList, true);
    assert.equal(options.subtree, true);
    assert.deepEqual(page.observers[0]?.target, { kind: "head" });

    page.setMeta("");
    assert.deepEqual(page.sent, []);
    page.setMeta("tok-2");
    await Promise.resolve();

    assert.deepEqual(JSON.parse(JSON.stringify(page.sent)), [PAIR("tok-2")]);
  });

  test("still pairs when the code is pasted long after the page loaded", async () => {
    const page = harness();
    for (let i = 0; i < 50; i += 1) page.setMeta("");
    page.setMeta("late-token");
    await Promise.resolve();

    assert.deepEqual(JSON.parse(JSON.stringify(page.sent)), [PAIR("late-token")]);
  });

  test("sends again when the token changes in the same tab (401, then a new code)", async () => {
    const page = harness("token-A");
    page.setMeta(""); // the UI removes the tag on a 401
    page.setMeta("token-B"); // the user pastes the new code
    await Promise.resolve();

    assert.deepEqual(JSON.parse(JSON.stringify(page.sent)), [PAIR("token-A"), PAIR("token-B")]);
    assert.equal(page.observers[0]?.connected, true);
  });

  test("identical values are not sent twice", async () => {
    const page = harness();
    page.setMeta("token-A");
    page.setMeta("token-A");
    page.setMeta(" token-A ");
    page.setMeta("token-B");
    page.setMeta("token-B");
    await Promise.resolve();

    assert.deepEqual(JSON.parse(JSON.stringify(page.sent)), [PAIR("token-A"), PAIR("token-B")]);
  });

  test("the same token published again after the tag was removed is sent again", async () => {
    const page = harness("token-A");
    page.setMeta("");
    page.setMeta("token-A");
    await Promise.resolve();

    assert.deepEqual(JSON.parse(JSON.stringify(page.sent)), [PAIR("token-A"), PAIR("token-A")]);
  });
});
