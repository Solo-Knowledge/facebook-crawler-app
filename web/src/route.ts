import { useSyncExternalStore } from "react";

/** A screen address after the `#/`: `nhom`, `luot-chay/<id>`, ... */
export type Route = string;

export const SCREENS = ["tong-quan", "session", "nhom", "luot-chay", "bao-cao", "he-thong"] as const;

/** Empty when no screen is named; the app picks one once it knows how far the setup is. */
function read(): Route {
  return window.location.hash.replace(/^#\/?/, "");
}

function subscribe(onChange: () => void): () => void {
  window.addEventListener("hashchange", onChange);
  return () => window.removeEventListener("hashchange", onChange);
}

export function useRoute(): [Route, (to: Route) => void] {
  const route = useSyncExternalStore(subscribe, read);
  return [
    route,
    (to: Route) => {
      window.location.hash = `#/${to}`;
    },
  ];
}

export function hrefOf(to: Route): string {
  return `#/${to}`;
}
