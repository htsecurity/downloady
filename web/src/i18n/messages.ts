/** Translations for values that come from the server (codes, enums). */
import { ApiError } from "../api/client.ts";
import type { ErrorCode, JobPhase, JobStatus, MediaKind, Preset } from "../api/schemas.ts";
import { platformName } from "../lib/platforms.ts";
import type { MessageKey } from "./es.ts";
import { hasKey, type Translate } from "./translate.ts";

export const presetKey = (preset: Preset): MessageKey => `preset.${preset}`;
export const presetHintKey = (preset: Preset): MessageKey => `presetHint.${preset}`;
export const statusKey = (status: JobStatus): MessageKey => `status.${status}`;
export const phaseKey = (phase: JobPhase): MessageKey => `phase.${phase}`;
export const kindKey = (kind: MediaKind): MessageKey => `kind.${kind}`;
export const errorKey = (code: ErrorCode): MessageKey => `error.${code}`;
export const errorHintKey = (code: ErrorCode): MessageKey => `errorHint.${code}`;

export function collectionLabel(t: Translate, type: string | null | undefined): string {
  const key = `collection.${type ?? "other"}`;
  return t(hasKey(key) ? key : "collection.other");
}

export function platformLabel(t: Translate, key: string): string {
  if (key === "generic") return t("platform.generic");
  if (key === "direct") return t("platform.direct");
  return platformName(key);
}

/** User-facing text for anything thrown by the API client. */
export function apiErrorMessage(t: Translate, error: unknown): string {
  if (!(error instanceof ApiError)) return t("common.errorTitle");
  const apiKey = `apiError.${error.code}`;
  if (hasKey(apiKey)) return t(apiKey);
  const engineKey = `error.${error.code}`;
  if (hasKey(engineKey)) return t(engineKey);
  if (error.status === 404) return t("apiError.not_found");
  if (error.status === 409) return t("apiError.conflict");
  return t("apiError.generic", { status: error.status });
}

/** Hint for an engine ErrorCode returned by /api/inspect, if any. */
export function apiErrorHint(t: Translate, error: unknown): string | null {
  if (!(error instanceof ApiError)) return null;
  const key = `errorHint.${error.code}`;
  return hasKey(key) ? t(key) : null;
}
