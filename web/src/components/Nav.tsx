import { Pending } from "../pending/Pending";
import { hrefOf, type Route } from "../route";

const ITEMS: { route: string; label: string }[] = [
  { route: "tong-quan", label: "Tổng quan" },
  { route: "session", label: "Session" },
  { route: "nhom", label: "Nhóm" },
  { route: "luot-chay", label: "Lượt chạy" },
  { route: "bao-cao", label: "Báo cáo" },
  { route: "he-thong", label: "Hệ thống" },
];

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
      <Pending feature="worker">
        <p className="muted">Chạy ngầm: chưa có trạng thái thật.</p>
        <button type="button">Tạm dừng tất cả</button>
      </Pending>
    </nav>
  );
}
