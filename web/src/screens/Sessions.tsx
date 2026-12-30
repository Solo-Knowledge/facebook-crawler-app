import { useEffect, useState } from "react";
import { ApiError, api } from "../api/client";
import {
  cancelOperation,
  startOperation,
  useAction,
  useInvalidate,
  useOperation,
  useSessions,
  type Session,
} from "../api/queries";
import { Confirm } from "../components/Confirm";
import { Table } from "../components/Table";
import { Tag } from "../components/Tag";
import { SESSION_STATUS, formatTime } from "../format";
import { AddGroups } from "./dialogs/AddGroups";
import { CookieImport } from "./dialogs/CookieImport";

const RUNNING_TEXT: Record<string, string> = {
  login: "Cửa sổ trình duyệt đã mở, hãy đăng nhập ở đó",
  check: "Đang kiểm tra session trên Facebook",
  "joined-groups": "Đang quét danh sách nhóm đã tham gia",
};

export function Sessions() {
  const sessions = useSessions();
  const invalidate = useInvalidate();
  const [operationId, setOperationId] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [deleting, setDeleting] = useState<Session | null>(null);
  const [adding, setAdding] = useState<Session | null>(null);
  const [importing, setImporting] = useState(false);
  const operation = useOperation(operationId);
  const status = operation.data?.status;

  useEffect(() => {
    if (status && status !== "RUNNING") void invalidate("sessions", "setup", "groups");
  }, [status]);

  const start = useAction(
    async (request: { path: string; body?: unknown }) => {
      setProblem(null);
      try {
        const started = await startOperation(request.path, request.body);
        setOperationId(started.id);
      } catch (error) {
        setProblem(error instanceof ApiError ? error.message : "Không thực hiện được");
      }
    },
    ["sessions"],
  );
  const cancel = useAction(async (id: string) => {
    setProblem(null);
    try {
      await cancelOperation(id);
      await operation.refetch();
    } catch (error) {
      setProblem(error instanceof ApiError ? error.message : "Không hủy được");
    }
  });
  const pause = useAction(
    async (request: { session: Session; paused: boolean }) => {
      setProblem(null);
      try {
        await api.post(`/sessions/${request.session.id}/paused`, { paused: request.paused });
      } catch (error) {
        setProblem(error instanceof ApiError ? error.message : "Không đổi được trạng thái session");
      }
    },
    ["sessions", "groups", "queue"],
  );
  const remove = useAction(
    async (id: string) => {
      try {
        await api.del(`/sessions/${id}`);
        setDeleting(null);
      } catch (error) {
        setDeleting(null);
        setProblem(error instanceof ApiError ? error.message : "Không xóa được");
      }
    },
    ["sessions", "groups", "setup"],
  );

  const running = operation.data?.status === "RUNNING";
  const rows = sessions.data ?? [];

  return (
    <section>
      <div className="page-head">
        <h1>Session</h1>
        <div className="actions">
          <button type="button" data-opens="cookie-import" onClick={() => setImporting(true)}>
            Nhập cookie
          </button>
          <button
            type="button"
            className="primary"
            disabled={running}
            onClick={() => start.mutate({ path: "/sessions/login", body: {} })}
          >
            Đăng nhập session mới
          </button>
        </div>
      </div>
      <p className="muted">
        Mỗi session là một tài khoản Facebook đã đăng nhập trong một trình duyệt riêng của app.
      </p>

      {operation.data && (
        <div
          role={operation.data.status === "FAILED" ? "alert" : "status"}
          className={`notice notice-${operation.data.status === "FAILED" ? "bad" : "info"}`}
        >
          {running ? (
            <>
              <span>{RUNNING_TEXT[operation.data.kind] ?? "Đang chạy"}</span>
              <button
                type="button"
                aria-label={operation.data.kind === "login" ? "Hủy đăng nhập" : "Hủy thao tác"}
                onClick={() => cancel.mutate(operation.data.id)}
              >
                Hủy
              </button>
            </>
          ) : (
            <span>{operation.data.message}</span>
          )}
        </div>
      )}
      {problem && (
        <div role="alert" className="notice notice-bad">
          {problem}
        </div>
      )}

      {sessions.isSuccess && rows.length === 0 ? (
        <p className="empty">Chưa có session nào. Bấm “Đăng nhập session mới” để bắt đầu.</p>
      ) : (
        <Table
          label="Danh sách session"
          head={
            <>
              <th>Session</th>
              <th>Tài khoản</th>
              <th>Trạng thái</th>
              <th>Kiểm tra lúc</th>
              <th>Nhóm</th>
              <th>Thao tác</th>
            </>
          }
        >
          {rows.map((session) => {
            const state = SESSION_STATUS[session.status] ?? {
              text: session.status,
              tone: "mute" as const,
            };
            const disabled = session.busy || running;
            return (
              <tr key={session.id}>
                <td>{session.name}</td>
                <td>{session.account_id}</td>
                <td>
                  <Tag tone={state.tone}>{state.text}</Tag>
                  {session.paused && <Tag tone="warn">Tạm dừng</Tag>}
                  {session.busy && <Tag tone="accent">Đang bận</Tag>}
                </td>
                <td>{session.checked_at ? formatTime(session.checked_at) : "Chưa kiểm tra"}</td>
                <td>{session.group_count}</td>
                <td className="row-actions">
                  <button
                    type="button"
                    aria-label={`Kiểm tra ${session.name}`}
                    disabled={disabled}
                    onClick={() =>
                      start.mutate({ path: `/sessions/${session.id}/check` })
                    }
                  >
                    Kiểm tra
                  </button>
                  <button
                    type="button"
                    aria-label={`Đăng nhập lại ${session.name}`}
                    disabled={disabled}
                    onClick={() =>
                      start.mutate({
                        path: "/sessions/login",
                        body: { session_id: session.id },
                      })
                    }
                  >
                    {session.status === "CHALLENGED" ? "Xác minh" : "Đăng nhập lại"}
                  </button>
                  <button
                    type="button"
                    aria-label={`${session.paused ? "Tiếp tục" : "Tạm dừng"} ${session.name}`}
                    disabled={pause.isPending}
                    onClick={() => pause.mutate({ session, paused: !session.paused })}
                  >
                    {session.paused ? "Tiếp tục" : "Tạm dừng"}
                  </button>
                  <button
                    type="button"
                    aria-label={`Thêm nhóm từ ${session.name}`}
                    disabled={disabled}
                    onClick={() => setAdding(session)}
                  >
                    Quét nhóm
                  </button>
                  <button
                    type="button"
                    className="danger"
                    aria-label={`Xóa ${session.name}`}
                    disabled={disabled}
                    onClick={() => setDeleting(session)}
                  >
                    Xóa
                  </button>
                </td>
              </tr>
            );
          })}
        </Table>
      )}

      {deleting && (
        <Confirm
          title="Xóa session"
          confirmLabel="Xóa"
          busy={remove.isPending}
          onCancel={() => setDeleting(null)}
          onConfirm={() => remove.mutate(deleting.id)}
        >
          <p>
            Xóa <strong>{deleting.name}</strong> sẽ xóa thư mục trình duyệt của session này. Bài đã
            lưu và các nhóm được giữ; nhóm chuyển sang “Chưa có session”.
          </p>
        </Confirm>
      )}
      {importing && <CookieImport onClose={() => setImporting(false)} />}
      {adding && <AddGroups initialSession={adding.id} onClose={() => setAdding(null)} />}
    </section>
  );
}
