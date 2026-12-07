/** Tiny external store for the live-connection state (read with useSyncExternalStore). */
export type ConnectionStatus = "connecting" | "open" | "lost";

type Listener = () => void;

let status: ConnectionStatus = "connecting";
let retryHandler: (() => void) | null = null;
const listeners = new Set<Listener>();

export const connectionStore = {
  getSnapshot: (): ConnectionStatus => status,
  subscribe: (listener: Listener): (() => void) => {
    listeners.add(listener);
    return () => listeners.delete(listener);
  },
  set: (next: ConnectionStatus): void => {
    if (next === status) return;
    status = next;
    for (const listener of listeners) listener();
  },
  setRetryHandler: (handler: (() => void) | null): void => {
    retryHandler = handler;
  },
  retry: (): void => {
    retryHandler?.();
  },
};
