import { useState } from "react";
import { ApiError, api } from "../api/client";
import { useAction, useQueue, useRuns, type Run } from "../api/queries";
import { RunningList } from "../components/RunningList";
import { Table } from "../components/Table";
import { Tag } from "../components/Tag";
import { RESULT_TONE, formatDuration, formatTime } from "../format";
import { hrefOf } from "../route";
import { Backfill } from "./pending/Backfill";
import { FailedFiles } from "./pending/FailedFiles";
import { Upcoming } from "./pending/Upcoming";

function StepTag({ run, kind }: { run: Run; kind: string }) {
  const step = run.steps.find((s) => s.kind === kind);
  if (!step) return <span className="muted">Không có</span>;
  return <Tag tone={step.result ? (RESULT_TONE[step.result] ?? "mute") : "accent"}>{step.label}</Tag>;
}

export function lastReason(run: Run): string {
  const step = [...run.steps].reverse().find((s) => s.reason !== "");
  return step ? step.reason_text : "";
}

const PAGE = 100;

export function Runs() {
  const queue = useQueue();
  const [shown, setShown] = useState(PAGE);
  // One more than is shown tells whether there are older runs.
  const runs = useRuns(shown + 1);
  const [problem, setProblem] = useState<string | null>(null);
  const [backfilling, setBackfilling] = useState(false);
  const stop = useAction(
    async (all: boolean) => {
      setProblem(null);
      try {
        await api.post("/queue/stop", { all });
      } catch (error) {
        setProblem(error instanceof ApiError ? error.message : "Không dừng được");
      }
    },
    ["queue", "groups", "runs"],
  );
  const running = queue.data?.running ?? [];
  const waiting = queue.data?.waiting ?? [];

  return (
    <section>
      <div className="page-head">
        <h1>Lượt chạy</h1>
        <div className="actions">
          <button type="button" data-opens="backfill" onClick={() => setBackfilling(true)}>
            Lấy bài cũ
          </button>
          <button
            type="button"
            className="danger"
            disabled={running.length === 0 && waiting.length === 0}
            onClick={() => stop.mutate(true)}
          >
            Dừng tất cả
          </button>
        </div>
      </div>
      {problem && (
        <div role="alert" className="notice notice-bad">
          {problem}
        </div>
      )}
      {queue.data?.problem && (
        <div role="alert" className="notice notice-bad">
          Chạy ngầm đang vướng lỗi: {queue.data.problem.message}
        </div>
      )}

      <div className="two">
        <section className="panel" aria-label="Đang chạy">
          <RunningList />
        </section>
        <section className="panel" aria-label="Đang chờ">
          {waiting.length === 0 ? (
            <p className="muted">Không có nhóm nào đang chờ</p>
          ) : (
            <ol>
              {waiting.map((item) => (
                <li key={item.target_id}>{item.group_name}</li>
              ))}
            </ol>
          )}
        </section>
      </div>

      <Upcoming />

      <h2>Lịch sử</h2>
      {runs.isSuccess && runs.data.length === 0 ? (
        <p className="empty">Chưa có lượt chạy nào.</p>
      ) : (
        <Table
          label="Lịch sử lượt chạy"
          head={
            <>
              <th>Nhóm</th>
              <th>Session</th>
              <th>Bắt đầu</th>
              <th>Thời gian</th>
              <th>Bài</th>
              <th>Bình luận</th>
              <th>Dừng vì</th>
            </>
          }
        >
          {(runs.data ?? []).slice(0, shown).map((run) => (
            <tr key={run.id}>
              <td>
                <a
                  href={hrefOf(`luot-chay/${run.id}`)}
                  aria-label={`Xem lượt chạy ${run.group_name}`}
                >
                  {run.group_name}
                </a>
              </td>
              <td>{run.session_name || "Không rõ session"}</td>
              <td>{formatTime(run.started_at)}</td>
              <td>{formatDuration(run.started_at, run.finished_at)}</td>
              <td>
                <StepTag run={run} kind="DISCOVER" />
              </td>
              <td>
                <StepTag run={run} kind="COMMENTS" />
              </td>
              <td>{lastReason(run)}</td>
            </tr>
          ))}
        </Table>
      )}

      {(runs.data?.length ?? 0) > shown && (
        <div className="actions left">
          <button type="button" onClick={() => setShown(shown + PAGE)}>
            Xem lượt cũ hơn
          </button>
        </div>
      )}

      <FailedFiles />
      {backfilling && <Backfill onClose={() => setBackfilling(false)} />}
    </section>
  );
}
