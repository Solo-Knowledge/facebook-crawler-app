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
    ? [data.current?.target_id ?? "", data.current?.run_id ?? "", ...data.waiting.map((w) => w.target_id)].join("|")
    : null;
  useEffect(() => {
    if (signature === null) return;
    for (const key of ["groups", "runs", "sessions", "run", "overview"]) {
      void client.invalidateQueries({ queryKey: [key] });
    }
  }, [signature, client]);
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
  // An empty address opens the overview once all four setup steps are done, else the setup.
  // When the setup cannot be read the groups open, so the page is never left blank. The choice
  // is made once: later changes (a step finishing) must not move the page under the user.
  const [landing, setLanding] = useState<string | null>(null);
  useEffect(() => {
    if (landing !== null) return;
    const first = setup.data;
    if (first) {
      setLanding(
        first.browser && first.session && first.group && first.run ? "tong-quan" : "thiet-lap",
      );
    } else if (setup.isError) {
      setLanding("nhom");
    }
  }, [landing, setup.data, setup.isError]);
  const route = raw !== "" ? raw : landing;
  const lost = useConnectionLost();
  useReloadOnQueueChange();
  return (
    <div className="shell">
      <Nav route={route ?? ""} />
      <main>
        {lost && (
          <div role="alert" className="banner">
            Mất kết nối với app. Hãy kiểm tra cửa sổ lệnh đang chạy app, rồi mở lại địa chỉ trong đó.
          </div>
        )}
        {route !== null ? <Screen route={route} /> : <p className="muted">Đang tải…</p>}
      </main>
    </div>
  );
}
