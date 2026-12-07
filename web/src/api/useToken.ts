import { useSyncExternalStore } from "react";
import { isVerifyingLink, linkWasRefused, tokenStore, tokenWasRejected } from "./token.ts";

/** The current pairing token; re-renders when it is set or forgotten (401). */
export function useToken(): string | null {
  return useSyncExternalStore(tokenStore.subscribe, tokenStore.getSnapshot);
}

/** True while a `#token=` link is being checked against the server. */
export function useVerifyingLink(): boolean {
  return useSyncExternalStore(tokenStore.subscribe, isVerifyingLink);
}

/** The last link's code was refused (dismiss with dismissLinkNotice). */
export function useLinkRefused(): boolean {
  return useSyncExternalStore(tokenStore.subscribe, linkWasRefused);
}

/** The saved token was refused by the server (401). */
export function useTokenRejected(): boolean {
  return useSyncExternalStore(tokenStore.subscribe, tokenWasRejected);
}
