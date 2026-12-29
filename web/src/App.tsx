import { useEffect } from "react";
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
    default:
      return <Groups />;
  }
}

export function App() {
  const [raw] = useRoute();
  const setup = useSetup();
  // An empty address opens the overview once the three first steps are done, else the groups.
  const first = setup.data;
  const route =
    raw !== ""
      ? raw
      : first
        ? first.browser && first.session && first.group
          ? "tong-quan"
          : "nhom"
        : null;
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
        {route !== null && <Screen route={route} />}
      </main>
    </div>
  );
}
