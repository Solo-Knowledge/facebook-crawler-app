import { useState } from "react";
import { ApiError, api } from "../api/client";
import { useAction, useOverview, useQueue, type Overview as OverviewData } from "../api/queries";
import { BarChart } from "../components/BarChart";

type Item = OverviewData["attention"][number];

const BUTTONS: Record<string, { text: string; to: (item: Item) => string }> = {
  BROWSER_NOT_SET: { text: "Chọn trình duyệt", to: () => "he-thong" },
  BROWSER_FAILED: { text: "Mở Hệ thống", to: () => "he-thong" },
  QUEUE_HALTED: { text: "Xem hàng chờ", to: () => "nhom" },
  GROUP_SKIPPED: { text: "Mở Nhóm", to: () => "nhom" },
  SESSION_LOGIN: { text: "Đăng nhập", to: () => "session" },
  SESSION_CHALLENGED: { text: "Xác minh", to: () => "session" },
  GROUP_NO_SESSION: { text: "Chọn session", to: () => "nhom" },
  RUN_FAILED: { text: "Xem lượt chạy", to: (item) => `luot-chay/${item.target_id ?? ""}` },
  DISK_LOW: { text: "Mở Hệ thống", to: () => "he-thong" },
};

function Attention({ items }: { items: Item[] }) {
  return (
    <ul className="attention">
      {items.map((item) => {
        const button = BUTTONS[item.code];
        return (
          <li key={`${item.code}/${item.subject}/${item.target_id ?? ""}`}>
            <div>
              <strong>{item.subject}</strong>
              <div className="muted">{item.detail}</div>
            </div>
            {button && (
              <button
                type="button"
                onClick={() => {
                  window.location.hash = `#/${button.to(item)}`;
                }}
              >
                {button.text}
              </button>
            )}
          </li>
        );
      })}
    </ul>
  );
}

function Running() {
  const queue = useQueue();
  const [problem, setProblem] = useState<string | null>(null);
  const stop = useAction(
    async () => {
      setProblem(null);
      try {
        await api.post("/queue/stop", { all: false });
      } catch (error) {
        setProblem(error instanceof ApiError ? error.message : "Không dừng được");
      }
    },
    ["queue", "groups", "runs"],
  );
  const current = queue.data?.current;
  if (!queue.data) return <p className="muted">Đang tải</p>;
  if (!current) return <p className="muted">Không có nhóm nào đang chạy</p>;
  const progress = current.progress;
  const text = current.stopping
    ? "Đang dừng"
    : progress
      ? progress.step === "COMMENTS"
        ? `Đang đọc bình luận: ${progress.comment_posts_done}/${progress.comment_posts_total} bài`
        : `Đang đọc bài: ${progress.posts_seen}/${progress.posts_limit} bài`
      : "Đang chạy";
  return (
    <>
      <p>
        {current.group_name} · {text}
      </p>
      {problem && (
        <div role="alert" className="notice notice-bad">
          {problem}
        </div>
      )}
      <button type="button" disabled={current.stopping || stop.isPending} onClick={() => stop.mutate(undefined)}>
        Dừng nhóm đang chạy
      </button>
    </>
  );
}

const shortDay = (iso: string) => `${iso.slice(8, 10)}/${iso.slice(5, 7)}`;

/** What needs doing comes first, then what is running, then the numbers. */
export function Overview() {
  const overview = useOverview();
  const data = overview.data;
  const today = data?.today;
  return (
    <section>
      <div className="page-head">
        <h1>Tổng quan</h1>
      </div>
      {overview.isError && (
        <div role="alert" className="notice notice-bad">
          {overview.error.message}
        </div>
      )}
      <div className="panel">
        <h2>Cần xử lý{data ? ` (${data.attention.length})` : ""}</h2>
        {overview.isPending && <p className="muted">Đang tải</p>}
        {data && data.attention.length > 0 && <Attention items={data.attention} />}
        {overview.isSuccess && data?.attention.length === 0 && <p>Không có việc cần xử lý</p>}
      </div>
      <div className="panel">
        <h2>Đang chạy</h2>
        <Running />
      </div>
      <div className="panel">
        <h2>Số liệu hôm nay</h2>
        {today && (
          <dl className="facts">
            <dt>Bài mới</dt>
            <dd>{today.new}</dd>
            <dt>Bài cũ, có thay đổi</dt>
            <dd>{today.changed}</dd>
            <dt>Bài cũ, không đổi</dt>
            <dd>{today.unchanged}</dd>
            <dt>Tổng cộng bài đang lưu</dt>
            <dd>{today.total}</dd>
            <dt>Bình luận mới</dt>
            <dd>{today.comments_new ?? "—"}</dd>
          </dl>
        )}
      </div>
      <div className="panel">
        <h2>Bài mới trong 7 ngày</h2>
        {data && (
          <BarChart
            label="Bài mới trong 7 ngày"
            bars={data.week.map((d) => ({ name: shortDay(d.day), value: d.counts.new }))}
          />
        )}
      </div>
    </section>
  );
}
