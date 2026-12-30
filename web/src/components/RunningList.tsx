import { useState } from "react";
import { ApiError, api } from "../api/client";
import { useAction, useQueue } from "../api/queries";
import { formatTime } from "../format";

type Item = NonNullable<ReturnType<typeof useQueue>["data"]>["running"][number];

function stepText(item: Item): string {
  const progress = item.progress;
  if (item.stopping) return "Đang dừng, chờ trình duyệt đóng";
  if (!progress) return "Đang chuẩn bị";
  return progress.step === "COMMENTS"
    ? `Đang đọc bình luận: ${progress.comment_posts_done}/${progress.comment_posts_total} bài, ${progress.comments} bình luận`
    : `Đang đọc bài: ${progress.posts_seen}/${progress.posts_limit} bài (${progress.new} mới, ${progress.changed} có thay đổi, ${progress.unchanged} không đổi)`;
}

/** One entry per visit that is running: group, session, step, progress and its own stop button. */
export function RunningList({ compact }: { compact?: boolean }) {
  const queue = useQueue();
  const [problem, setProblem] = useState<string | null>(null);
  const stop = useAction(
    async (targetId: string) => {
      setProblem(null);
      try {
        await api.post("/queue/stop", { target_id: targetId });
      } catch (error) {
        setProblem(error instanceof ApiError ? error.message : "Không dừng được");
      }
    },
    ["queue", "groups", "runs"],
  );
  if (!queue.data) return <p className="muted">Đang tải</p>;
  const running = queue.data.running;
  if (running.length === 0) {
    return (
      <p className="muted">
        {compact ? "Không có nhóm nào đang chạy" : "Không có lượt nào đang chạy"}
      </p>
    );
  }
  return (
    <>
      {problem && (
        <div role="alert" className="notice notice-bad">
          {problem}
        </div>
      )}
      <ul className="running-list">
        {running.map((item) => (
          <li key={item.target_id} data-target={item.target_id}>
            {compact ? (
              <p>
                {item.group_name} · {item.session_name} · {stepText(item)}
              </p>
            ) : (
              <>
                <h3>{item.group_name}</h3>
                <p className="muted">
                  Session {item.session_name || "không rõ"} · bắt đầu {formatTime(item.started_at)}
                </p>
                <p>{stepText(item)}</p>
              </>
            )}
            <button
              type="button"
              aria-label={`Dừng ${item.group_name}`}
              disabled={item.stopping || stop.isPending}
              onClick={() => stop.mutate(item.target_id)}
            >
              Dừng
            </button>
          </li>
        ))}
      </ul>
    </>
  );
}
