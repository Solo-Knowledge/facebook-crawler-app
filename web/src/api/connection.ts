import { useSyncExternalStore } from "react";

let lost = false;
const listeners = new Set<() => void>();

/** Called by the client after every request: did the app answer at all? */
export function reportConnection(ok: boolean): void {
  if (lost === !ok) return;
  lost = !ok;
  listeners.forEach((listener) => listener());
}

export function useConnectionLost(): boolean {
  return useSyncExternalStore(
    (onChange) => {
      listeners.add(onChange);
      return () => listeners.delete(onChange);
    },
    () => lost,
  );
}
