import { api } from "../api/client";
import { useAction, useQueue } from "../api/queries";
import { hrefOf, type Route } from "../route";

const ITEMS: { route: string; label: string }[] = [
  { route: "tong-quan", label: "Tổng quan" },
  { route: "session", label: "Session" },
  { route: "nhom", label: "Nhóm" },
  { route: "luot-chay", label: "Lượt chạy" },
  { route: "bao-cao", label: "Báo cáo" },
  { route: "he-thong", label: "Hệ thống" },
];

function workerLine(queue: NonNullable<ReturnType<typeof useQueue>["data"]>): string {
  const n = queue.running.length;
  if (queue.paused && n > 0) return `Chạy ngầm: đang tạm dừng, chờ ${n} nhóm chạy xong`;
  if (queue.paused) return "Chạy ngầm: đã tạm dừng";
  if (queue.problem) return "Chạy ngầm: đang vướng lỗi";
  if (n > 0) return `Chạy ngầm: đang chạy ${n} nhóm`;
  if (queue.waiting.length > 0) return "Chạy ngầm: đang khởi động";
  return "Chạy ngầm: đang nghỉ";
}

function WorkerMenu() {
  const queue = useQueue();
  const toggle = useAction(async (paused: boolean) => {
    await api.put("/queue/paused", { paused });
  }, ["queue", "groups"]);
  const data = queue.data;
  if (!data) return <p className="muted">Chạy ngầm: đang đọc trạng thái</p>;
  const line = workerLine(data);
  return (
    <div className="worker-menu">
      <p className="muted">
        {data.problem && !data.paused ? <a href={hrefOf("tong-quan")}>{line}</a> : line}
      </p>
      <button
        type="button"
        disabled={toggle.isPending}
        onClick={() => toggle.mutate(!data.paused)}
      >
        {data.paused ? "Tiếp tục" : "Tạm dừng tất cả"}
      </button>
    </div>
  );
}

export function Nav({ route }: { route: Route }) {
  const current = route.split("/")[0];
  return (
    <nav aria-label="Menu chính" className="nav">
      <div className="brand">Facebook Crawler</div>
      <ul>
        {ITEMS.map((item) => (
          <li key={item.route}>
            <a
              href={hrefOf(item.route)}
              aria-current={current === item.route ? "page" : undefined}
            >
              {item.label}
            </a>
          </li>
        ))}
      </ul>
      <WorkerMenu />
    </nav>
  );
}
