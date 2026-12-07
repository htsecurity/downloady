import assert from "node:assert/strict";
import { describe, test } from "node:test";

import { TOKEN_HEADER, checkConnection, createJobs, getHealth, listJobs, request } from "../lib/api.js";
import { SERVER, TOKEN, fakeFetch, hangingFetch, job, json } from "./helpers.js";

/** @param {RequestInit} init */
function headersOf(init) {
  return /** @type {Record<string, string>} */ (init.headers);
}

describe("getHealth", () => {
  test("accepts a Downloady server without sending the token", async () => {
    // Arrange
    const { fetchImpl, calls } = fakeFetch(() => json(200, { app: "downloady", version: "0.1.0" }));
    // Act
    const result = await getHealth(SERVER, { fetchImpl });
    // Assert
    assert.deepEqual(result, { ok: true, data: { app: "downloady", version: "0.1.0" } });
    assert.equal(calls[0].url, `${SERVER}/api/health`);
    assert.equal(headersOf(calls[0].init)[TOKEN_HEADER], undefined);
  });

  test("rejects another app answering on the port", async () => {
    const { fetchImpl } = fakeFetch(() => json(200, { status: "ok" }));
    const result = await getHealth(SERVER, { fetchImpl });
    assert.equal(result.ok, false);
    assert.equal(!result.ok && result.error, "not_downloady");
  });

  test("reports a network error when fetch throws", async () => {
    const { fetchImpl } = fakeFetch(() => {
      throw new TypeError("Failed to fetch");
    });
    const result = await getHealth(SERVER, { fetchImpl });
    assert.deepEqual(result, { ok: false, error: "network", status: 0, detail: "Failed to fetch" });
  });

  test("reports a timeout when the server does not answer in time", async () => {
    const result = await getHealth(SERVER, { fetchImpl: hangingFetch, timeoutMs: 20 });
    assert.deepEqual(result, { ok: false, error: "timeout", status: 0, detail: "timeout" });
  });
});

describe("listJobs", () => {
  test("sends the token header and the limit", async () => {
    const { fetchImpl, calls } = fakeFetch(() => json(200, { items: [job()], total: 1 }));
    const result = await listJobs({ serverUrl: SERVER, token: TOKEN }, 5, { fetchImpl });
    assert.equal(result.ok, true);
    assert.equal(result.ok && result.data.items[0].title, "Synthetic Test Clip");
    assert.equal(calls[0].url, `${SERVER}/api/jobs?limit=5`);
    assert.equal(calls[0].init.method, "GET");
    assert.equal(headersOf(calls[0].init)[TOKEN_HEADER], TOKEN);
  });

  test("maps 401 to unauthorized with the server detail", async () => {
    const { fetchImpl } = fakeFetch(() => json(401, { detail: "invalid_token" }));
    const result = await listJobs({ serverUrl: SERVER, token: "bad" }, 1, { fetchImpl });
    assert.deepEqual(result, { ok: false, error: "unauthorized", status: 401, detail: "invalid_token" });
  });

  test("rejects a body that is not a job list", async () => {
    const { fetchImpl } = fakeFetch(() => json(200, { items: "nope" }));
    const result = await listJobs({ serverUrl: SERVER, token: TOKEN }, 1, { fetchImpl });
    assert.equal(!result.ok && result.error, "bad_response");
  });
});

describe("createJobs", () => {
  test("POSTs urls and preset as JSON with the token", async () => {
    // Arrange
    const created = { items: [job({ status: "queued", progress: 0 })], total: 1 };
    const { fetchImpl, calls } = fakeFetch(() => json(201, created));
    const url = "https://archive.org/details/synthetic-item";
    // Act
    const result = await createJobs({ serverUrl: SERVER, token: TOKEN }, [url], "audio_mp3", {
      fetchImpl,
    });
    // Assert
    assert.equal(result.ok, true);
    assert.equal(calls[0].url, `${SERVER}/api/jobs`);
    assert.equal(calls[0].init.method, "POST");
    const headers = headersOf(calls[0].init);
    assert.equal(headers[TOKEN_HEADER], TOKEN);
    assert.equal(headers["Content-Type"], "application/json");
    assert.deepEqual(JSON.parse(String(calls[0].init.body)), { urls: [url], preset: "audio_mp3" });
  });

  test("maps validation errors to http with a readable detail", async () => {
    const detail = [{ loc: ["body", "urls", 0], msg: "only http(s) URLs are supported" }];
    const { fetchImpl } = fakeFetch(() => json(422, { detail }));
    const result = await createJobs({ serverUrl: SERVER, token: TOKEN }, ["x"], "auto", { fetchImpl });
    assert.equal(!result.ok && result.error, "http");
    assert.equal(!result.ok && result.status, 422);
    assert.match(!result.ok ? result.detail : "", /only http/);
  });
});

describe("request", () => {
  test("reports bad_response for a non-JSON 200", async () => {
    const { fetchImpl } = fakeFetch(() => new Response("<html>", { status: 200 }));
    const result = await request(SERVER, "/api/health", { method: "GET" }, { fetchImpl });
    assert.equal(!result.ok && result.error, "bad_response");
  });

  test("reports http errors without a JSON body", async () => {
    const { fetchImpl } = fakeFetch(() => new Response("forbidden", { status: 403 }));
    const result = await request(SERVER, "/api/jobs", { method: "GET" }, { fetchImpl });
    assert.deepEqual(result, { ok: false, error: "http", status: 403, detail: "" });
  });
});

describe("checkConnection", () => {
  const config = { serverUrl: SERVER, token: TOKEN };

  test("is paired when health and the token check succeed", async () => {
    const { fetchImpl } = fakeFetch((url) =>
      url.endsWith("/api/health")
        ? json(200, { app: "downloady", version: "0.1.0" })
        : json(200, { items: [job()], total: 1 }),
    );
    const status = await checkConnection(config, 5, { fetchImpl });
    assert.equal(status.state, "paired");
    assert.equal(status.version, "0.1.0");
    assert.equal(status.jobs.length, 1);
  });

  test("is unpaired when the token is rejected", async () => {
    const { fetchImpl } = fakeFetch((url) =>
      url.endsWith("/api/health")
        ? json(200, { app: "downloady", version: "0.1.0" })
        : json(401, { detail: "invalid_token" }),
    );
    const status = await checkConnection(config, 5, { fetchImpl });
    assert.equal(status.state, "unpaired");
  });

  test("is unpaired without calling /api/jobs when there is no token", async () => {
    const { fetchImpl, calls } = fakeFetch(() => json(200, { app: "downloady", version: "0.1.0" }));
    const status = await checkConnection({ serverUrl: SERVER, token: "" }, 5, { fetchImpl });
    assert.equal(status.state, "unpaired");
    assert.equal(calls.length, 1);
  });

  test("is offline when nothing answers", async () => {
    const status = await checkConnection(config, 5, { fetchImpl: hangingFetch, timeoutMs: 20 });
    assert.equal(status.state, "offline");
  });

  test("is not_downloady when another app answers", async () => {
    const { fetchImpl } = fakeFetch(() => json(200, { hello: "world" }));
    const status = await checkConnection(config, 5, { fetchImpl });
    assert.equal(status.state, "not_downloady");
  });

  test("is error when the job list fails for another reason", async () => {
    const { fetchImpl } = fakeFetch((url) =>
      url.endsWith("/api/health")
        ? json(200, { app: "downloady", version: "0.1.0" })
        : json(500, { detail: "boom" }),
    );
    const status = await checkConnection(config, 5, { fetchImpl });
    assert.deepEqual(
      { state: status.state, detail: status.detail },
      { state: "error", detail: "boom" },
    );
  });
});
