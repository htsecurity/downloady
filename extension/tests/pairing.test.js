import assert from "node:assert/strict";
import { describe, test } from "node:test";

import { evaluatePairing, senderOrigin, tokenFromMessage } from "../lib/pairing.js";
import { SERVER, TOKEN, fakeFetch, json } from "./helpers.js";

const EXT_ID = "abcdefghijklmnopabcdefghijklmnop";
const message = { type: "downloady:pair", token: TOKEN };
const goodSender = { id: EXT_ID, origin: SERVER, url: `${SERVER}/` };
const context = { extensionId: EXT_ID, config: { serverUrl: SERVER, token: "" } };

/** A Downloady server that accepts only TOKEN. */
function server() {
  return fakeFetch((url, init) => {
    if (url.endsWith("/api/health")) return json(200, { app: "downloady", version: "0.1.0" });
    const headers = /** @type {Record<string, string>} */ (init.headers);
    return headers["X-Downloady-Token"] === TOKEN
      ? json(200, { items: [], total: 0 })
      : json(401, { detail: "invalid_token" });
  });
}

describe("tokenFromMessage", () => {
  test("extracts a well-formed token", () => {
    assert.equal(tokenFromMessage(message), TOKEN);
  });

  test("rejects other messages and malformed tokens", () => {
    assert.equal(tokenFromMessage(null), null);
    assert.equal(tokenFromMessage({ type: "other", token: TOKEN }), null);
    assert.equal(tokenFromMessage({ type: "downloady:pair", token: 5 }), null);
    assert.equal(tokenFromMessage({ type: "downloady:pair", token: "  " }), null);
    assert.equal(tokenFromMessage({ type: "downloady:pair", token: "a b" }), null);
    assert.equal(tokenFromMessage({ type: "downloady:pair", token: "x".repeat(513) }), null);
  });
});

describe("senderOrigin", () => {
  test("uses sender.origin, else the origin of sender.url", () => {
    assert.equal(senderOrigin({ origin: SERVER }), SERVER);
    assert.equal(senderOrigin({ url: `${SERVER}/library?x=1` }), SERVER);
    assert.equal(senderOrigin({ origin: "null", url: `${SERVER}/` }), SERVER);
    assert.equal(senderOrigin({}), "");
  });
});

describe("evaluatePairing", () => {
  test("pairs when origin, health and token all check out", async () => {
    const { fetchImpl, calls } = server();
    const result = await evaluatePairing(message, goodSender, context, { fetchImpl });
    assert.deepEqual(result, { outcome: "paired", token: TOKEN });
    assert.deepEqual(
      calls.map((call) => call.url),
      [`${SERVER}/api/health`, `${SERVER}/api/jobs?limit=1`],
    );
  });

  test("ignores messages from another extension", async () => {
    const { fetchImpl, calls } = server();
    const sender = { ...goodSender, id: "someoneelse" };
    const result = await evaluatePairing(message, sender, context, { fetchImpl });
    assert.equal(result.outcome, "ignored");
    assert.equal(calls.length, 0);
  });

  test("rejects a page on another port without contacting it", async () => {
    const { fetchImpl, calls } = server();
    const sender = { id: EXT_ID, origin: "http://127.0.0.1:3000", url: "http://127.0.0.1:3000/" };
    const result = await evaluatePairing(message, sender, context, { fetchImpl });
    assert.deepEqual(result, { outcome: "wrong_origin", token: null });
    assert.equal(calls.length, 0);
  });

  test("treats localhost and 127.0.0.1 as different origins", async () => {
    const { fetchImpl } = server();
    const sender = { id: EXT_ID, origin: "http://localhost:9797", url: "http://localhost:9797/" };
    const result = await evaluatePairing(message, sender, context, { fetchImpl });
    assert.equal(result.outcome, "wrong_origin");
  });

  test("rejects a token the server does not accept", async () => {
    const { fetchImpl } = server();
    const bad = { type: "downloady:pair", token: "forged-token" };
    const result = await evaluatePairing(bad, goodSender, context, { fetchImpl });
    assert.deepEqual(result, { outcome: "invalid_token", token: null });
  });

  test("rejects when the origin is not a Downloady server", async () => {
    const { fetchImpl } = fakeFetch(() => json(200, { app: "something-else" }));
    const result = await evaluatePairing(message, goodSender, context, { fetchImpl });
    assert.equal(result.outcome, "not_downloady");
  });

  test("reports offline when the server is unreachable", async () => {
    const { fetchImpl } = fakeFetch(() => {
      throw new TypeError("Failed to fetch");
    });
    const result = await evaluatePairing(message, goodSender, context, { fetchImpl });
    assert.equal(result.outcome, "offline");
  });

  test("reports offline when the token check fails for another reason", async () => {
    const { fetchImpl } = fakeFetch((url) =>
      url.endsWith("/api/health") ? json(200, { app: "downloady" }) : json(500, {}),
    );
    const result = await evaluatePairing(message, goodSender, context, { fetchImpl });
    assert.equal(result.outcome, "offline");
  });

  test("is a no-op when the same token is already stored", async () => {
    const { fetchImpl, calls } = server();
    const paired = { extensionId: EXT_ID, config: { serverUrl: SERVER, token: TOKEN } };
    const result = await evaluatePairing(message, goodSender, paired, { fetchImpl });
    assert.equal(result.outcome, "already_paired");
    assert.equal(calls.length, 0);
  });
});
