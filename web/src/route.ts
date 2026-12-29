import { useSyncExternalStore } from "react";

/** A screen address after the `#/`: `nhom`, `luot-chay/<id>`, ... */
export type Route = string;

export const SCREENS = ["tong-quan", "session", "nhom", "luot-chay", "bao-cao", "he-thong"] as const;

function read(): Route {
  const raw = window.location.hash.replace(/^#\/?/, "");
  return raw === "" ? "nhom" : raw;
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
