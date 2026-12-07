/**
 * Pairing token. The server never puts it in a page: it arrives in the `#token=` fragment
 * of the link printed by `downloady serve` (or is pasted on the connect screen), is kept
 * in localStorage, and is forgotten as soon as the API answers 401. A link's token is only
 * a candidate: it is checked against the server before it replaces anything.
 */
const STORAGE_KEY = "downloady.token";
const FRAGMENT_PARAM = "token";
/** Read by the browser extension's content script (extension/content/pair.js). */
const META_NAME = "downloady-token";
/** Same rule as the server (security.check_env_token): printable ASCII without spaces, 16 to 512 characters. */
const TOKEN_PATTERN = /^[\x21-\x7E]{16,512}$/;
/** Authenticated, cheap: the same check the extension uses. */
const VERIFY_PATH = "/api/jobs?limit=1";
/** A link check that hangs must not keep the tab on "Connecting…": give up and keep what we have. */
const VERIFY_TIMEOUT_MS = 10_000;

type Listener = () => void;

let current: string | null | undefined;
let rejected = false;
/** After a 401 the build-time dev token (VITE_DOWNLOADY_TOKEN) is not reused. */
let forgotten = false;
/** A `#token=` candidate is being checked against the server. */
let verifying = false;
/** The last `#token=` link carried a code the server refused (or a malformed one). */
let linkRefused = false;
/** Only the latest link check may apply its result. */
let linkSeq = 0;
const listeners = new Set<Listener>();

function notify(): void {
  for (const listener of listeners) listener();
}

/** Trimmed token, or null when it breaks the token rule (see TOKEN_PATTERN). */
export function normalizeToken(raw: string | null | undefined): string | null {
  const value = raw?.trim() ?? "";
  return TOKEN_PATTERN.test(value) ? value : null;
}

function readStorage(): string | null {
  try {
    return normalizeToken(window.localStorage.getItem(STORAGE_KEY));
  } catch {
    return null;
  }
}

function writeStorage(token: string | null): void {
  try {
    if (token) window.localStorage.setItem(STORAGE_KEY, token);
    else window.localStorage.removeItem(STORAGE_KEY);
  } catch {
    // Storage disabled (private mode policies): the token lives in memory only.
  }
}

function envToken(): string | null {
  if (forgotten) return null;
  const fallback: unknown = import.meta.env.VITE_DOWNLOADY_TOKEN;
  return typeof fallback === "string" ? normalizeToken(fallback) : null;
}

/** `none`: no `#token=`; `malformed`: present but breaks the token rule. */
export type FragmentToken = { kind: "none" } | { kind: "malformed" } | { kind: "token"; token: string };

/** Takes `#token=…` out of the address bar (keeping path, query and other fragment params). */
export function consumeFragmentToken(win: Window = window): FragmentToken {
  const hash = win.location.hash.replace(/^#/, "");
  if (!hash) return { kind: "none" };
  const params = new URLSearchParams(hash);
  if (!params.has(FRAGMENT_PARAM)) return { kind: "none" };
  const token = normalizeToken(params.get(FRAGMENT_PARAM));
  params.delete(FRAGMENT_PARAM);
  const rest = params.toString();
  const { pathname, search } = win.location;
  win.history.replaceState(win.history.state, "", `${pathname}${search}${rest ? `#${rest}` : ""}`);
  return token ? { kind: "token", token } : { kind: "malformed" };
}

/** Saved sources in order: localStorage, dev build fallback. Links go through adoptLinkToken. */
export function initToken(): string | null {
  current = readStorage() ?? envToken();
  return current;
}

export function getToken(): string | null {
  if (current === undefined) return initToken();
  return current;
}

/** The saved token was refused by the server (the connect screen says so). */
export function tokenWasRejected(): boolean {
  return rejected;
}

/** A `#token=` link is being checked; the UI shows a short "connecting" state. */
export function isVerifyingLink(): boolean {
  return verifying;
}

/** The last link's code was not valid (the stored token, if any, was kept). */
export function linkWasRefused(): boolean {
  return linkRefused;
}

export function dismissLinkNotice(): void {
  if (!linkRefused) return;
  linkRefused = false;
  notify();
}

/** Store a token the server accepted (connect screen, verified link). */
export function setToken(token: string): void {
  current = token;
  rejected = false;
  linkRefused = false;
  writeStorage(token);
  publishPairingMeta(token);
  notify();
}

function signOut(): void {
  current = null;
  rejected = true;
  linkRefused = false; // the connect screen must say the saved code failed, not an old link
  forgotten = true;
  removePairingMeta();
  notify();
}

/**
 * Called on a 401: forget `sent` unless another token replaced it in the meantime. Storage is
 * shared by every tab: it is cleared only if it still holds `sent`, and a newer token another
 * tab saved there is adopted instead of signing out.
 */
export function forgetToken(sent: string | null): void {
  if (sent === null || sent !== getToken()) return;
  const stored = readStorage();
  if (stored && stored !== sent) {
    current = stored;
    rejected = false;
    notify();
    return;
  }
  if (stored === sent) writeStorage(null);
  signOut();
}

function applyLinkResult(candidate: string, result: VerifyResult): void {
  if (result === "ok") {
    setToken(candidate);
    return;
  }
  if (result === "invalid") linkRefused = true;
  else if (!getToken()) {
    // Server unreachable and nothing else to use: keep the link's token, as a paste would be.
    current = candidate;
    writeStorage(candidate);
  }
  notify();
}

/** Reads a `#token=` link, removes it from the address bar and checks it before storing it. */
export async function adoptLinkToken(win: Window = window): Promise<void> {
  const link = consumeFragmentToken(win);
  if (link.kind === "none") return;
  const seq = ++linkSeq;
  const sameAsStored = link.kind === "token" && link.token === getToken();
  if (link.kind === "malformed" || sameAsStored) {
    verifying = false;
    linkRefused = link.kind === "malformed";
    notify();
    return;
  }
  verifying = true;
  linkRefused = false;
  notify();
  const result = await verifyToken(link.token);
  if (seq !== linkSeq) return;
  verifying = false;
  applyLinkResult(link.token, result);
}

/** Another tab stored a token (adopt it) or forgot this tab's token (sign out too). */
function onStorage(event: StorageEvent): void {
  if (event.key !== STORAGE_KEY) return;
  const next = readStorage();
  const mine = getToken();
  if (next === mine) return;
  if (next) {
    current = next;
    rejected = false;
    notify();
    return;
  }
  if (mine !== null && normalizeToken(event.oldValue) === mine) signOut();
}

/**
 * Handles the link in the address bar now and whenever it changes in the open tab (a pasted
 * link is a same-document navigation), and follows token changes made by other tabs.
 */
export function startTokenSync(win: Window = window): () => void {
  const onHashChange = (): void => void adoptLinkToken(win);
  void adoptLinkToken(win);
  win.addEventListener("hashchange", onHashChange);
  win.addEventListener("storage", onStorage);
  return () => {
    win.removeEventListener("hashchange", onHashChange);
    win.removeEventListener("storage", onStorage);
  };
}

export const tokenStore = {
  subscribe: (listener: Listener): (() => void) => {
    listeners.add(listener);
    return () => listeners.delete(listener);
  },
  getSnapshot: (): string | null => getToken(),
};

/** For tests only. */
export function resetTokenCache(): void {
  current = undefined;
  rejected = false;
  forgotten = false;
  verifying = false;
  linkRefused = false;
  linkSeq += 1;
  removePairingMeta();
}

/** Lets the browser extension pair: only ever called with a token the server accepted. */
export function publishPairingMeta(token: string, doc: Document = document): void {
  const existing = doc.head.querySelector<HTMLMetaElement>(`meta[name="${META_NAME}"]`);
  if (existing?.content === token) return;
  existing?.remove();
  const meta = doc.createElement("meta");
  meta.name = META_NAME;
  meta.content = token;
  doc.head.append(meta);
}

export function removePairingMeta(doc: Document = document): void {
  for (const meta of doc.head.querySelectorAll(`meta[name="${META_NAME}"]`)) meta.remove();
}

export type VerifyResult = "ok" | "invalid" | "unreachable";

/** Checks a candidate token directly (not through request(), which sends the stored one). */
export async function verifyToken(token: string): Promise<VerifyResult> {
  try {
    const response = await fetch(VERIFY_PATH, {
      headers: { Accept: "application/json", "X-Downloady-Token": token },
      credentials: "same-origin",
      signal: AbortSignal.timeout(VERIFY_TIMEOUT_MS),
    });
    if (response.ok) return "ok";
    return response.status === 401 ? "invalid" : "unreachable";
  } catch {
    return "unreachable";
  }
}

/**
 * GET-only URL with the token in the query. The server accepts a query token only on
 * /api/events and /api/library/{id}/file|thumbnail (media tags, download links, SSE).
 */
export function withToken(path: string, params: Record<string, string> = {}): string {
  const search = new URLSearchParams(params);
  const token = getToken();
  if (token) search.set("token", token);
  const query = search.toString();
  return query ? `${path}?${query}` : path;
}

export function eventsUrl(): string {
  return withToken("/api/events");
}

export function libraryFileUrl(id: string, download = false): string {
  return withToken(
    `/api/library/${encodeURIComponent(id)}/file`,
    download ? { download: "1" } : {},
  );
}

export function libraryThumbnailUrl(id: string): string {
  return withToken(`/api/library/${encodeURIComponent(id)}/thumbnail`);
}
