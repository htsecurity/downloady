import { request } from "./client.ts";
import {
  adoptLinkToken,
  dismissLinkNotice,
  forgetToken,
  getToken,
  initToken,
  isVerifyingLink,
  libraryFileUrl,
  libraryThumbnailUrl,
  linkWasRefused,
  normalizeToken,
  resetTokenCache,
  setToken,
  startTokenSync,
  tokenStore,
  tokenWasRejected,
  verifyToken,
  withToken,
} from "./token.ts";

const KEY = "downloady.token";
const STORED = "stored-token-0001";
const GOOD = "good-link-token-0002";
const BAD = "bad-link-token-00003";
const NEWER = "newer-token-from-tab2";
const metaContent = () => document.head.querySelector<HTMLMetaElement>('meta[name="downloady-token"]')?.content ?? null;
const headerOf = (init: RequestInit | undefined) => (init?.headers as Record<string, string> | undefined)?.["X-Downloady-Token"];

/** A server that accepts only `accepted` on authenticated routes. */
function serverAccepting(accepted: string) {
  return vi.fn<typeof fetch>().mockImplementation((_input, init) =>
    Promise.resolve(new Response("{}", { status: headerOf(init) === accepted ? 200 : 401 })),
  );
}

function storageEvent(oldValue: string | null, newValue: string | null): StorageEvent {
  return new StorageEvent("storage", { key: KEY, oldValue, newValue, storageArea: window.localStorage });
}

beforeEach(() => {
  window.localStorage.clear();
  window.history.replaceState(null, "", "/");
  resetTokenCache();
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("token sources", () => {
  test("falls back to localStorage, then to nothing", () => {
    window.localStorage.setItem(KEY, STORED);
    expect(initToken()).toBe(STORED);

    window.localStorage.clear();
    resetTokenCache();
    expect(getToken()).toBeNull();
  });

  test("normalizeToken trims and accepts printable ASCII without spaces, 16 to 512 characters", () => {
    expect(normalizeToken(`  ${STORED} `)).toBe(STORED);
    expect(normalizeToken("a+b/c=d&e#f~!@$%^*()[]{}")).toBe("a+b/c=d&e#f~!@$%^*()[]{}");
    expect(normalizeToken("x".repeat(512))).toBe("x".repeat(512));
    expect(normalizeToken("")).toBeNull();
    expect(normalizeToken(null)).toBeNull();
    expect(normalizeToken("short-token-15ch")).not.toBeNull();
    expect(normalizeToken("short-token-15c")).toBeNull();
    expect(normalizeToken("token with spaces inside")).toBeNull();
    expect(normalizeToken("token\twith\ttabs-inside")).toBeNull();
    expect(normalizeToken("tóken-with-accents-ñ")).toBeNull();
    expect(normalizeToken("x".repeat(513))).toBeNull();
  });
});

describe("#token= link", () => {
  test("is taken out of the address bar at once and stored only after the server accepts it", async () => {
    vi.stubGlobal("fetch", serverAccepting(GOOD));
    window.history.replaceState({ keep: 1 }, "", `/library?q=x#token=${GOOD}&tab=2`);

    const done = adoptLinkToken();

    expect(window.location.pathname).toBe("/library");
    expect(window.location.search).toBe("?q=x");
    expect(window.location.hash).toBe("#tab=2");
    expect(window.history.state).toEqual({ keep: 1 });
    expect(isVerifyingLink()).toBe(true);
    expect(window.localStorage.getItem(KEY)).toBeNull();
    expect(getToken()).toBeNull();

    await done;

    expect(isVerifyingLink()).toBe(false);
    expect(getToken()).toBe(GOOD);
    expect(window.localStorage.getItem(KEY)).toBe(GOOD);
    expect(metaContent()).toBe(GOOD);
    expect(linkWasRefused()).toBe(false);
  });

  test("a good link replaces the stored token", async () => {
    window.localStorage.setItem(KEY, STORED);
    initToken();
    vi.stubGlobal("fetch", serverAccepting(GOOD));
    window.history.replaceState(null, "", `/#token=${GOOD}`);

    await adoptLinkToken();

    expect(getToken()).toBe(GOOD);
    expect(window.localStorage.getItem(KEY)).toBe(GOOD);
  });

  test("a refused link keeps the stored token and raises a dismissible notice", async () => {
    window.localStorage.setItem(KEY, STORED);
    initToken();
    vi.stubGlobal("fetch", serverAccepting(STORED));
    window.history.replaceState(null, "", `/#token=${BAD}`);
    const listener = vi.fn();
    const unsubscribe = tokenStore.subscribe(listener);

    await adoptLinkToken();
    unsubscribe();

    expect(getToken()).toBe(STORED);
    expect(window.localStorage.getItem(KEY)).toBe(STORED);
    expect(linkWasRefused()).toBe(true);
    expect(tokenWasRejected()).toBe(false);
    expect(listener).toHaveBeenCalled();

    dismissLinkNotice();
    expect(linkWasRefused()).toBe(false);
  });

  test("a 401 after a refused link says the saved code failed, not the old link", async () => {
    window.localStorage.setItem(KEY, STORED);
    initToken();
    vi.stubGlobal("fetch", serverAccepting(STORED));
    window.history.replaceState(null, "", `/#token=${BAD}`);
    await adoptLinkToken();
    expect(linkWasRefused()).toBe(true);

    forgetToken(STORED); // the saved code stops working later, banner never dismissed

    expect(tokenWasRejected()).toBe(true);
    expect(linkWasRefused()).toBe(false);
  });

  test("a refused link with nothing stored leaves the browser unpaired, with the notice", async () => {
    vi.stubGlobal("fetch", serverAccepting(GOOD));
    window.history.replaceState(null, "", `/#token=${BAD}`);

    await adoptLinkToken();

    expect(getToken()).toBeNull();
    expect(window.localStorage.getItem(KEY)).toBeNull();
    expect(linkWasRefused()).toBe(true);
  });

  test("a malformed link is refused without asking the server", async () => {
    const fetchMock = serverAccepting(GOOD);
    vi.stubGlobal("fetch", fetchMock);
    window.history.replaceState(null, "", "/#token=a%20b");

    await adoptLinkToken();

    expect(fetchMock).not.toHaveBeenCalled();
    expect(window.location.hash).toBe("");
    expect(linkWasRefused()).toBe(true);

    // Non-ASCII would make fetch() throw on the header (looks like "unreachable"): refused too.
    window.history.replaceState(null, "", `/#token=${encodeURIComponent("snowman-\u2603-token-0001")}`);
    await adoptLinkToken();
    expect(fetchMock).not.toHaveBeenCalled();
    expect(getToken()).toBeNull();
    expect(window.localStorage.getItem(KEY)).toBeNull();
  });

  test("server unreachable: the stored token is kept; with nothing stored the link token is stored", async () => {
    vi.stubGlobal("fetch", vi.fn<typeof fetch>().mockRejectedValue(new TypeError("offline")));
    window.localStorage.setItem(KEY, STORED);
    initToken();
    window.history.replaceState(null, "", `/#token=${GOOD}`);
    await adoptLinkToken();
    expect(getToken()).toBe(STORED);
    expect(window.localStorage.getItem(KEY)).toBe(STORED);
    expect(linkWasRefused()).toBe(false);

    window.localStorage.clear();
    resetTokenCache();
    window.history.replaceState(null, "", `/#token=${GOOD}`);
    await adoptLinkToken();
    expect(getToken()).toBe(GOOD);
    expect(window.localStorage.getItem(KEY)).toBe(GOOD);
  });

  test("the stored token in the link is not checked again", async () => {
    window.localStorage.setItem(KEY, STORED);
    initToken();
    const fetchMock = serverAccepting(STORED);
    vi.stubGlobal("fetch", fetchMock);
    window.history.replaceState(null, "", `/#token=${STORED}`);

    await adoptLinkToken();

    expect(fetchMock).not.toHaveBeenCalled();
    expect(isVerifyingLink()).toBe(false);
    expect(window.location.hash).toBe("");
  });

  test("only the latest link counts when two are checked at once", async () => {
    vi.stubGlobal("fetch", serverAccepting(GOOD));
    window.history.replaceState(null, "", `/#token=${GOOD}`);
    const first = adoptLinkToken();
    window.history.replaceState(null, "", `/#token=${BAD}`);
    const second = adoptLinkToken();

    await Promise.all([first, second]);

    expect(getToken()).toBeNull();
    expect(linkWasRefused()).toBe(true);
    expect(isVerifyingLink()).toBe(false);
  });

  test("a link pasted into the already open tab (hashchange) is picked up", async () => {
    vi.stubGlobal("fetch", serverAccepting(GOOD));
    const stop = startTokenSync();

    window.history.replaceState(null, "", `/#token=${GOOD}`);
    window.dispatchEvent(new HashChangeEvent("hashchange"));

    await vi.waitFor(() => expect(getToken()).toBe(GOOD));
    expect(window.location.hash).toBe("");
    stop();
  });

  test("an unrelated fragment is left alone", async () => {
    window.history.replaceState(null, "", "/#section");
    await adoptLinkToken();
    expect(window.location.hash).toBe("#section");
    expect(isVerifyingLink()).toBe(false);
  });
});

describe("forgetting", () => {
  test("forgetToken clears storage, memory and the pairing meta, and notifies", () => {
    setToken(STORED);
    const listener = vi.fn();
    const unsubscribe = tokenStore.subscribe(listener);

    forgetToken(STORED);
    unsubscribe();

    expect(getToken()).toBeNull();
    expect(window.localStorage.getItem(KEY)).toBeNull();
    expect(metaContent()).toBeNull();
    expect(tokenWasRejected()).toBe(true);
    expect(listener).toHaveBeenCalledTimes(1);
  });

  test("a late 401 for an old token does not wipe a newer one", () => {
    setToken(NEWER);
    forgetToken(STORED);
    expect(getToken()).toBe(NEWER);
  });

  test("a stale tab's 401 does not wipe the newer token another tab stored, and adopts it", () => {
    setToken(STORED);
    window.localStorage.setItem(KEY, NEWER); // another tab, no storage event seen yet

    forgetToken(STORED);

    expect(window.localStorage.getItem(KEY)).toBe(NEWER);
    expect(getToken()).toBe(NEWER);
    expect(tokenWasRejected()).toBe(false);
  });

  test("any 401 from the API forgets the token that was sent", async () => {
    window.localStorage.setItem(KEY, STORED);
    initToken();
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValue(new Response(JSON.stringify({ detail: "invalid_token" }), { status: 401 }));
    vi.stubGlobal("fetch", fetchMock);

    await expect(request("GET", "/api/settings")).rejects.toMatchObject({ status: 401, code: "invalid_token" });

    expect(getToken()).toBeNull();
    expect(window.localStorage.getItem(KEY)).toBeNull();
  });
});

describe("tabs stay in sync", () => {
  test("a token stored by another tab is adopted", () => {
    setToken(STORED);
    const stop = startTokenSync();
    const listener = vi.fn();
    const unsubscribe = tokenStore.subscribe(listener);

    window.localStorage.setItem(KEY, NEWER);
    window.dispatchEvent(storageEvent(STORED, NEWER));

    expect(getToken()).toBe(NEWER);
    expect(listener).toHaveBeenCalled();
    unsubscribe();
    stop();
  });

  test("another tab forgetting this tab's token signs this tab out too", () => {
    setToken(STORED);
    const stop = startTokenSync();

    window.localStorage.removeItem(KEY);
    window.dispatchEvent(storageEvent(STORED, null));

    expect(getToken()).toBeNull();
    expect(tokenWasRejected()).toBe(true);
    stop();
  });

  test("removal of some other token is ignored", () => {
    setToken(NEWER);
    const stop = startTokenSync();

    window.dispatchEvent(storageEvent(STORED, null));

    expect(getToken()).toBe(NEWER);
    stop();
  });
});

describe("pairing meta for the extension", () => {
  test("published only after an authenticated API success", async () => {
    window.localStorage.setItem(KEY, STORED);
    initToken();
    const fetchMock = vi.fn<typeof fetch>().mockImplementation(() => Promise.resolve(new Response("{}", { status: 200 })));
    vi.stubGlobal("fetch", fetchMock);

    await request("GET", "/api/health");
    expect(metaContent()).toBeNull();

    await request("GET", "/api/jobs");
    expect(metaContent()).toBe(STORED);
    expect(document.head.querySelectorAll('meta[name="downloady-token"]')).toHaveLength(1);
  });

  test("setToken publishes it right away", () => {
    setToken(GOOD);
    expect(metaContent()).toBe(GOOD);
  });
});

describe("verifyToken", () => {
  test("checks the candidate with its own header", async () => {
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValue(new Response("{}", { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);

    expect(await verifyToken("cand")).toBe("ok");

    const [url, init] = fetchMock.mock.calls[0] ?? [];
    expect(url).toBe("/api/jobs?limit=1");
    expect(headerOf(init)).toBe("cand");
    expect(init?.signal).toBeInstanceOf(AbortSignal); // a hung check gives up instead of spinning
  });

  test("maps 401 to invalid and failures to unreachable", async () => {
    vi.stubGlobal("fetch", vi.fn<typeof fetch>().mockResolvedValue(new Response("{}", { status: 401 })));
    expect(await verifyToken("x")).toBe("invalid");
    vi.stubGlobal("fetch", vi.fn<typeof fetch>().mockResolvedValue(new Response("{}", { status: 502 })));
    expect(await verifyToken("x")).toBe("unreachable");
    vi.stubGlobal("fetch", vi.fn<typeof fetch>().mockRejectedValue(new TypeError("offline")));
    expect(await verifyToken("x")).toBe("unreachable");
  });
});

test("media, download and SSE URLs carry the token as a query param", () => {
  setToken("t0k");
  expect(withToken("/api/events")).toBe("/api/events?token=t0k");
  expect(libraryFileUrl("a b", true)).toBe("/api/library/a%20b/file?download=1&token=t0k");
  expect(libraryThumbnailUrl("x")).toBe("/api/library/x/thumbnail?token=t0k");
});
