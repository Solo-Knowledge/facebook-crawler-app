import { useState } from "react";
import { ApiError, api } from "../../api/client";
import { useAction, useTask, type TaskInfo } from "../../api/queries";
import { formatTime } from "../../format";

export const TASK_EXPLANATION =
  "Windows gọi phần chạy ngầm mỗi 5 phút khi bạn đang đăng nhập, kể cả lúc khóa màn hình. Không cần mật khẩu Windows.";

function describe(task: TaskInfo): string {
  switch (task.state) {
    case "NOT_INSTALLED":
      return "Chưa cài";
    case "ACTIVE":
      return "Đang hoạt động";
    case "DISABLED":
      return "Đang bị tắt";
    case "WRONG_PROGRAM":
      return "Trỏ tới thư mục app cũ; hãy cài lại";
    case "UNSUPPORTED":
      return "Chỉ có trên Windows. Trên máy này “Chạy ngay” vẫn chạy ngầm được.";
    default:
      return "Không đọc được tình trạng";
  }
}

/** Install or remove the task; the message is the refusal of Windows, when there is one. */
export function useTaskActions() {
  const [problem, setProblem] = useState<string | null>(null);
  const call = (method: "post" | "delete") =>
    async () => {
      setProblem(null);
      try {
        await (method === "post" ? api.post("/system/task") : api.del("/system/task"));
      } catch (error) {
        setProblem(error instanceof ApiError ? error.message : "Không làm được");
      }
    };
  const keys = ["task", "setup"];
  return {
    problem,
    install: useAction(call("post"), keys),
    remove: useAction(call("delete"), keys),
  };
}

/** The Windows task that wakes the background worker. It never asks for a password. */
export function WindowsTask() {
  const query = useTask();
  const { problem, install, remove } = useTaskActions();
  const task = query.data;
  const state = task?.state;
  const busy = install.isPending || remove.isPending;
  return (
    <div className="panel" aria-label="Tác vụ Windows">
      <h2>Tác vụ Windows</h2>
      {query.isError && (
        <p role="alert" className="notice notice-bad">
          Không đọc được tình trạng tác vụ.
        </p>
      )}
      {task && (
        <>
          <p>Tình trạng: {describe(task)}</p>
          {state === "ACTIVE" && (
            <p className="muted">
              {task.last_wake_at
                ? `Lần gọi gần nhất: ${formatTime(task.last_wake_at)}`
                : "Windows chưa gọi lần nào"}
            </p>
          )}
          {state !== "UNSUPPORTED" && <p className="muted">{TASK_EXPLANATION}</p>}
        </>
      )}
      {problem && (
        <p role="alert" className="notice notice-bad">
          {problem}
        </p>
      )}
      {task && state !== "UNSUPPORTED" && (
        <div className="actions left">
          {state !== "ACTIVE" && (
            <button
              type="button"
              className="primary"
              disabled={busy}
              onClick={() => install.mutate(undefined)}
            >
              {state === "NOT_INSTALLED" ? "Cài tác vụ" : "Cài lại tác vụ"}
            </button>
          )}
          {state !== "NOT_INSTALLED" && (
            <button type="button" disabled={busy} onClick={() => remove.mutate(undefined)}>
              Gỡ tác vụ
            </button>
          )}
        </div>
      )}
    </div>
  );
}
