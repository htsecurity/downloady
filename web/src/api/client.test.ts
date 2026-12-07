import { z } from "zod";
import { ApiError, errorFromBody, request } from "./client.ts";
import { resetTokenCache } from "./token.ts";

describe("errorFromBody", () => {
  test("plain string detail becomes the code", () => {
    const error = errorFromBody(401, { detail: "invalid_token" });
    expect(error.code).toBe("invalid_token");
    expect(error.status).toBe(401);
  });

  test("engine error detail object keeps code and message", () => {
    const error = errorFromBody(422, { detail: { code: "bot_check", message: "Sign in to confirm" } });
    expect(error.code).toBe("bot_check");
    expect(error.message).toBe("Sign in to confirm");
  });

  test("FastAPI validation list becomes issues", () => {
    const error = errorFromBody(422, { detail: [{ loc: ["body", "concurrency"], msg: "too big", type: "x" }] });
    expect(error.code).toBe("validation");
    expect(error.issues).toEqual([{ loc: ["body", "concurrency"], msg: "too big" }]);
  });

  test("unknown body falls back to http status code", () => {
    expect(errorFromBody(500, null).code).toBe("http_500");
  });
});

describe("request", () => {
  const fetchMock = vi.fn<typeof fetch>();

  beforeEach(() => {
    document.head.innerHTML = '<meta name="downloady-token" content=""><meta name="downloady-token" content="secret-token">';
    resetTokenCache();
    vi.stubGlobal("fetch", fetchMock);
  });

  afterEach(() => {
    fetchMock.mockReset();
    document.head.innerHTML = "";
    resetTokenCache();
  });

  test("sends the token header and parses the response with the schema", async () => {
    fetchMock.mockResolvedValue(new Response(JSON.stringify({ removed: 2 }), { status: 200 }));

    const result = await request("POST", "/api/jobs/clear", { schema: z.object({ removed: z.number() }) });

    expect(result.removed).toBe(2);
    const init = fetchMock.mock.calls[0]?.[1];
    expect((init?.headers as Record<string, string>)["X-Downloady-Token"]).toBe("secret-token");
  });

  test("204 responses resolve without parsing", async () => {
    fetchMock.mockResolvedValue(new Response(null, { status: 204 }));
    await expect(request("DELETE", "/api/jobs/x")).resolves.toBeUndefined();
  });

  test("responses that do not match the schema raise bad_response", async () => {
    fetchMock.mockResolvedValue(new Response(JSON.stringify({ removed: "two" }), { status: 200 }));
    await expect(request("POST", "/api/jobs/clear", { schema: z.object({ removed: z.number() }) })).rejects.toMatchObject({
      code: "bad_response",
    });
  });

  test("network failures raise network_unreachable", async () => {
    fetchMock.mockRejectedValue(new TypeError("Failed to fetch"));
    await expect(request("GET", "/api/settings")).rejects.toBeInstanceOf(ApiError);
    await expect(request("GET", "/api/settings")).rejects.toMatchObject({ code: "network_unreachable", status: 0 });
  });

  test("query params skip empty values", async () => {
    fetchMock.mockResolvedValue(new Response(null, { status: 204 }));
    await request("GET", "/api/library", { query: { q: "", kind: "music", platform: null } });
    expect(fetchMock.mock.calls[0]?.[0]).toBe("/api/library?kind=music");
  });
});
