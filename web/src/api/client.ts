import type { z } from "zod";
import { forgetToken, getToken, publishPairingMeta } from "./token.ts";

export interface FieldIssue {
  loc: string[];
  msg: string;
}

/** Any non-2xx answer, a network failure, or a response that did not match its schema. */
export class ApiError extends Error {
  readonly status: number;
  /** Machine code: server detail code, ErrorCode, "network_unreachable", "bad_response"... */
  readonly code: string;
  readonly issues: FieldIssue[];

  constructor(status: number, code: string, message: string, issues: FieldIssue[] = []) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.issues = issues;
  }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function toIssue(raw: unknown): FieldIssue | null {
  if (!isRecord(raw)) return null;
  const loc = Array.isArray(raw.loc) ? raw.loc.map(String) : [];
  const msg = typeof raw.msg === "string" ? raw.msg : "";
  return { loc, msg };
}

/** FastAPI `detail`: "code" | {code, message} | [{loc, msg, type}, ...]. */
export function errorFromBody(status: number, body: unknown): ApiError {
  const detail = isRecord(body) ? body.detail : undefined;
  if (typeof detail === "string") return new ApiError(status, detail, detail);
  if (isRecord(detail) && typeof detail.code === "string") {
    const message = typeof detail.message === "string" ? detail.message : detail.code;
    return new ApiError(status, detail.code, message);
  }
  if (Array.isArray(detail)) {
    const issues = detail.map(toIssue).filter((issue): issue is FieldIssue => issue !== null);
    const message = issues.map((issue) => `${issue.loc.join(".")}: ${issue.msg}`).join("; ");
    return new ApiError(status, "validation", message || "validation", issues);
  }
  return new ApiError(status, `http_${status}`, `HTTP ${status}`);
}

type Method = "GET" | "POST" | "PUT" | "DELETE";

interface RequestOptions<S extends z.ZodType | undefined> {
  body?: unknown;
  query?: Record<string, string | number | boolean | null | undefined>;
  schema?: S;
  signal?: AbortSignal;
}

function buildUrl(path: string, query: RequestOptions<undefined>["query"]): string {
  if (!query) return path;
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value !== null && value !== undefined && value !== "") params.set(key, String(value));
  }
  const search = params.toString();
  return search ? `${path}?${search}` : path;
}

async function readJson(response: Response): Promise<unknown> {
  const text = await response.text();
  if (!text) return null;
  try {
    return JSON.parse(text) as unknown;
  } catch {
    return null;
  }
}

/** The only /api route that answers without a token (its success proves nothing). */
const PUBLIC_PATHS = new Set(["/api/health"]);

async function send(method: Method, url: string, token: string | null, body: unknown, signal?: AbortSignal) {
  const headers: Record<string, string> = { Accept: "application/json" };
  if (token) headers["X-Downloady-Token"] = token;
  if (body !== undefined) headers["Content-Type"] = "application/json";
  try {
    return await fetch(url, {
      method,
      headers,
      body: body === undefined ? null : JSON.stringify(body),
      signal: signal ?? null,
      credentials: "same-origin",
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") throw error;
    throw new ApiError(0, "network_unreachable", "Network request failed");
  }
}

export async function request<S extends z.ZodType>(
  method: Method,
  path: string,
  options: RequestOptions<S> & { schema: S },
): Promise<z.infer<S>>;
export async function request(
  method: Method,
  path: string,
  options?: RequestOptions<undefined>,
): Promise<void>;
export async function request(
  method: Method,
  path: string,
  options: RequestOptions<z.ZodType | undefined> = {},
): Promise<unknown> {
  const token = getToken();
  const response = await send(method, buildUrl(path, options.query), token, options.body, options.signal);
  if (response.status === 401) forgetToken(token);
  if (!response.ok) throw errorFromBody(response.status, await readJson(response));
  if (token && token === getToken() && !PUBLIC_PATHS.has(path)) publishPairingMeta(token);
  if (!options.schema || response.status === 204) return undefined;
  const parsed = options.schema.safeParse(await readJson(response));
  if (!parsed.success) {
    throw new ApiError(response.status, "bad_response", parsed.error.message);
  }
  return parsed.data;
}
