import { useEffect, useState, type ReactNode } from "react";
import { ApiError, api } from "../api/client";
import {
  startOperation,
  useAction,
  useGroups,
  useInvalidate,
  useOperation,
  useQueue,
  useRuns,
  useSetup,
  type Run,
} from "../api/queries";
import { BrowserPicker } from "../components/BrowserPicker";
import { Tag } from "../components/Tag";
import { hrefOf, useRoute } from "../route";
import { AddGroups } from "./dialogs/AddGroups";
import { CookieImport } from "./dialogs/CookieImport";
import { lastReason } from "./Runs";
import { TASK_EXPLANATION, useTaskActions } from "./system/WindowsTask";

type State = "locked" | "open" | "done";

function Step({
  id,
  title,
  state,
  children,
}: {
  id: string;
  title: string;
  state: State;
  children: ReactNode;
}) {
  return (
    <li data-step={id} data-state={state} aria-current={state === "open" ? "step" : undefined}>
      <div className="step-head">
        <h2>{title}</h2>
        {state === "done" && <Tag tone="ok">Xong</Tag>}
      </div>
      {state === "locked" ? (
        <p className="muted">Hãy hoàn thành bước trước.</p>
      ) : (
        children
      )}
    </li>
  );
}

/** A feed step that read posts is what proves the whole chain works. */
function readPosts(run: Run): boolean {
  return run.steps.some(
    (s) => s.kind === "DISCOVER" && ["FIRST", "COMPLETE", "PARTIAL"].includes(s.result ?? ""),
  );
}

function SessionStep() {
  const invalidate = useInvalidate();
  const [operationId, setOperationId] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [importing, setImporting] = useState(false);
  const operation = useOperation(operationId);
  const status = operation.data?.status;
  const running = status === "RUNNING";

  useEffect(() => {
    if (status && status !== "RUNNING") void invalidate("sessions", "setup", "groups");
  }, [status]);

  const login = useAction(async () => {
    setProblem(null);
    try {
      setOperationId((await startOperation("/sessions/login", {})).id);
    } catch (error) {
      setProblem(error instanceof ApiError ? error.message : "Không đăng nhập được");
    }
  });
  return (
    <div>
      <p className="muted">Đăng nhập một tài khoản Facebook, hoặc nhập cookie đã có.</p>
      <div className="actions left">
        <button type="button" className="primary" disabled={running} onClick={() => login.mutate(undefined)}>
          Đăng nhập session mới
        </button>
        <button type="button" onClick={() => setImporting(true)}>
          Nhập cookie
        </button>
      </div>
      {running && <p className="muted">Cửa sổ trình duyệt đã mở, hãy đăng nhập ở đó.</p>}
      {operation.data && !running && (
        <p
          role={status === "FAILED" ? "alert" : "status"}
          className={`notice notice-${status === "FAILED" ? "bad" : "ok"}`}
        >
          {operation.data.message}
        </p>
      )}
      {problem && (
        <p role="alert" className="notice notice-bad">
          {problem}
        </p>
      )}
      {importing && (
        <CookieImport
          onClose={() => {
            setImporting(false);
            void invalidate("sessions", "setup");
          }}
        />
      )}
    </div>
  );
}

function GroupStep() {
  const [adding, setAdding] = useState(false);
  return (
    <div>
      <p className="muted">Dán địa chỉ nhóm hoặc chọn từ các nhóm tài khoản đã tham gia.</p>
      <div className="actions left">
        <button type="button" className="primary" onClick={() => setAdding(true)}>
          Thêm nhóm
        </button>
      </div>
      {adding && <AddGroups onClose={() => setAdding(false)} />}
    </div>
  );
}

function TrialStep() {
  const invalidate = useInvalidate();
  const groups = useGroups();
  const queue = useQueue();
  const runs = useRuns(50);
  const [chosen, setChosen] = useState("");
  const [trial, setTrial] = useState<{ target: string; since: number } | null>(null);
  const [problem, setProblem] = useState<string | null>(null);

  const list = groups.data ?? [];
  const target = chosen || list[0]?.id || "";
  const snapshot = queue.data;
  const active =
    trial !== null &&
    snapshot !== undefined &&
    (snapshot.running.some((r) => r.target_id === trial.target) ||
      snapshot.waiting.some((w) => w.target_id === trial.target));
  const ended = trial !== null && snapshot !== undefined && !active;
  // The newest run of that group that began after the click.
  const run =
    trial === null
      ? undefined
      : runs.data?.find(
          (r) =>
            r.target_id === trial.target &&
            r.finished_at !== null &&
            new Date(r.started_at).getTime() >= trial.since - 5000,
        );
  const good = run !== undefined && readPosts(run);

  useEffect(() => {
    if (run) void invalidate("setup");
  }, [run?.id]);

  const start = useAction(async () => {
    setProblem(null);
    try {
      const since = Date.now();
      await api.post("/runs", { group_ids: [target] });
      await invalidate("queue", "runs");
      setTrial({ target, since });
    } catch (error) {
      setProblem(error instanceof ApiError ? error.message : "Không chạy thử được");
    }
  });

  return (
    <div>
      <p className="muted">
        Đọc thử một nhóm bằng cấu hình mặc định để chắc chắn mọi thứ hoạt động. Có thể mất vài phút.
      </p>
      <div className="field">
        <label htmlFor="trial-group">Nhóm chạy thử</label>
        <select
          id="trial-group"
          value={target}
          disabled={active}
          onChange={(event) => setChosen(event.target.value)}
        >
          {list.map((group) => (
            <option key={group.id} value={group.id}>
              {group.name}
            </option>
          ))}
        </select>
      </div>
      <div className="actions left">
        <button
          type="button"
          className="primary"
          disabled={target === "" || active || start.isPending}
          onClick={() => start.mutate(undefined)}
        >
          Chạy thử
        </button>
      </div>
      {active && <p className="muted">Đang chạy thử, vui lòng chờ…</p>}
      {problem && (
        <p role="alert" className="notice notice-bad">
          {problem}
        </p>
      )}
      {ended && run === undefined && (
        <p className="muted">
          {runs.isFetching
            ? "Đang đọc kết quả của lượt chạy thử…"
            : "Không thấy kết quả của lượt chạy thử: nhóm đã rời hàng chờ mà chưa có lượt chạy nào xong. Hãy bấm “Chạy thử” lại hoặc xem màn hình Lượt chạy."}
        </p>
      )}
      {run && good && (
        <p role="status" className="notice notice-ok">
          Chạy thử xong: app đã đọc được bài.
        </p>
      )}
      {run && !good && (
        <p role="alert" className="notice notice-bad">
          Lượt chạy thử chưa đọc được bài: {lastReason(run) || "không rõ lý do"}.
        </p>
      )}
      {run && (
        <a href={hrefOf(`luot-chay/${run.id}`)}>Xem lượt chạy</a>
      )}
    </div>
  );
}

function TaskStep({ onSkip }: { onSkip: () => void }) {
  const { problem, install } = useTaskActions();
  return (
    <div>
      <p className="muted">{TASK_EXPLANATION}</p>
      {problem && (
        <p role="alert" className="notice notice-bad">
          {problem}
        </p>
      )}
      <div className="actions left">
        <button
          type="button"
          className="primary"
          disabled={install.isPending}
          onClick={() => install.mutate(undefined)}
        >
          Cài tác vụ
        </button>
        <button type="button" onClick={onSkip}>
          Bỏ qua
        </button>
      </div>
    </div>
  );
}

export function Setup() {
  const setup = useSetup();
  const [, go] = useRoute();
  const data = setup.data;
  const [skipped, setSkipped] = useState(false);
  // Null means this system has no Windows task: the step is not shown.
  const hasTask = data?.task !== null && data?.task !== undefined;
  const done = {
    browser: data?.browser ?? false,
    session: data?.session ?? false,
    group: data?.group ?? false,
    run: data?.run ?? false,
  };
  const order = ["browser", "session", "group", "run"] as const;
  const state = (key: (typeof order)[number]): State => {
    if (done[key]) return "done";
    const before = order.slice(0, order.indexOf(key));
    return before.every((k) => done[k]) ? "open" : "locked";
  };
  const all = order.every((key) => done[key]);

  return (
    <section>
      <div className="page-head">
        <h1>Thiết lập lần đầu</h1>
        <div className="actions">
          {all && (
            <button type="button" className="primary" onClick={() => go("tong-quan")}>
              Vào Tổng quan
            </button>
          )}
          <button type="button" onClick={() => go("nhom")}>
            Để sau
          </button>
        </div>
      </div>
      <p className="muted">{hasTask ? "Năm" : "Bốn"} bước, làm lần lượt. Mỗi bước xong mới mở bước sau.</p>
      {setup.isError && (
        <p role="alert" className="notice notice-bad">
          Không đọc được tiến trình thiết lập.
        </p>
      )}
      <ol className="setup-steps" aria-label="Các bước thiết lập">
        <Step id="browser" title="1. Trình duyệt" state={state("browser")}>
          <BrowserPicker />
        </Step>
        <Step id="session" title="2. Session" state={state("session")}>
          <SessionStep />
        </Step>
        <Step id="group" title="3. Nhóm" state={state("group")}>
          <GroupStep />
        </Step>
        <Step id="run" title="4. Chạy thử" state={state("run")}>
          <TrialStep />
        </Step>
        {hasTask && (
          <Step id="task" title="5. Chạy ngầm" state={data?.task ? "done" : "open"}>
            {skipped ? (
              <p className="muted">
                Đã bỏ qua. Có thể cài sau ở màn hình Hệ thống.
              </p>
            ) : (
              <TaskStep onSkip={() => setSkipped(true)} />
            )}
          </Step>
        )}
      </ol>
    </section>
  );
}
