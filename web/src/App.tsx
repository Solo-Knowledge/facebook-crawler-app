import { useEffect, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useConnectionLost } from "./api/connection";
import { useQueue, useSetup } from "./api/queries";
import { Nav } from "./components/Nav";
import { useRoute } from "./route";
import { Groups } from "./screens/Groups";
import { Overview } from "./screens/Overview";
import { Reports } from "./screens/Reports";
import { RunDetail } from "./screens/RunDetail";
import { Runs } from "./screens/Runs";
import { Setup } from "./screens/Setup";
import { Sessions } from "./screens/Sessions";
import { System } from "./screens/System";

/** Lists are read again whenever the queue changes who is running or waiting. */
function useReloadOnQueueChange(): void {
  const client = useQueryClient();
  const queue = useQueue();
  const data = queue.data;
  const signature = data
    ? [
        ...data.running.map((r) => `${r.target_id}/${r.run_id ?? ""}`),
        "|",
        ...data.waiting.map((w) => w.target_id),
      ].join(",")
    : null;
  useEffect(() => {
    if (signature === null) return;
    for (const key of ["groups", "runs", "sessions", "run", "overview"]) {
      void client.invalidateQueries({ queryKey: [key] });
    }
  }, [signature, client]);
}

/**
 * A link to another site always opens a new window. In the app window that means the default
 * browser, so Facebook never loads inside the app. Links that already ask for a new window are
 * left alone.
 */
function useLinksToOtherSitesOutside(): void {
  useEffect(() => {
    function onClick(event: MouseEvent) {
      if (event.defaultPrevented || event.button !== 0) return;
      const target = event.target;
      const link = target instanceof Element ? target.closest("a[href]") : null;
      if (!(link instanceof HTMLAnchorElement) || link.target === "_blank") return;
      if (link.origin === window.location.origin) return;
      event.preventDefault();
      window.open(link.href, "_blank", "noopener,noreferrer");
    }
    document.addEventListener("click", onClick);
    return () => document.removeEventListener("click", onClick);
  }, []);
}

function Screen({ route }: { route: string }) {
  const [name, id] = route.split("/");
  switch (name) {
    case "session":
      return <Sessions />;
    case "nhom":
      return <Groups />;
    case "luot-chay":
      return id ? <RunDetail key={id} id={id} /> : <Runs />;
    case "he-thong":
      return <System />;
    case "tong-quan":
      return <Overview />;
    case "bao-cao":
      return <Reports />;
    case "thiet-lap":
      return <Setup />;
    default:
      return <Groups />;
  }
}

export function App() {
  const [raw] = useRoute();
  const setup = useSetup();
  // An empty address opens the overview once a run has read posts, which needs every setup step,
  // else the setup. The other steps are not asked again: a session that expires later belongs to
  // the overview, which says what to do about it.
  // When the setup cannot be read the groups open, so the page is never left blank. The choice
  // is made once: later changes (a step finishing) must not move the page under the user.
  const [landing, setLanding] = useState<string | null>(null);
  useEffect(() => {
    if (landing !== null) return;
    const first = setup.data;
    if (first) {
      setLanding(first.run ? "tong-quan" : "thiet-lap");
    } else if (setup.isError) {
      setLanding("nhom");
    }
  }, [landing, setup.data, setup.isError]);
  const route = raw !== "" ? raw : landing;
  const lost = useConnectionLost();
  useReloadOnQueueChange();
  useLinksToOtherSitesOutside();
  return (
    <div className="shell">
      <Nav route={route ?? ""} />
      <main>
        {lost && (
          <div role="alert" className="banner">
            Mất kết nối với app. Hãy mở lại app.
          </div>
        )}
        {route !== null ? <Screen route={route} /> : <p className="muted">Đang tải…</p>}
      </main>
    </div>
  );
}
