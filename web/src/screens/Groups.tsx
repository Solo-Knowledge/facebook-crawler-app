import { useState } from "react";
import { ApiError, api } from "../api/client";
import {
  useAction,
  useGroups,
  useProfiles,
  useQueue,
  useSessions,
  useSetup,
  type Group,
} from "../api/queries";
import { Confirm } from "../components/Confirm";
import { Table } from "../components/Table";
import { Tag } from "../components/Tag";
import { formatTime } from "../format";
import { hrefOf } from "../route";
import { AddGroups } from "./dialogs/AddGroups";
import { AssignSession } from "./dialogs/AssignSession";
import { GroupConfig } from "./dialogs/GroupConfig";
import { ProfilesDialog } from "./dialogs/ProfilesDialog";
import { ScheduleDialog } from "./pending/ScheduleDialog";

const STEPS = [
  { key: "browser", label: "Chọn trình duyệt", where: "he-thong", link: "Mở màn hình Hệ thống" },
  { key: "session", label: "Đăng nhập tài khoản", where: "session", link: "Mở màn hình Session" },
  { key: "group", label: "Thêm nhóm", where: "", link: "" },
] as const;

function NextSteps() {
  const setup = useSetup();
  if (!setup.data) return null;
  const done = { browser: setup.data.browser, session: setup.data.session, group: setup.data.group };
  const next = STEPS.find((step) => !done[step.key]);
  if (!next) return null;
  return (
    <div className="panel">
      <h2>Việc cần làm tiếp theo</h2>
      <ol aria-label="Việc cần làm tiếp theo" className="steps">
        {STEPS.map((step) => (
          <li
            key={step.key}
            aria-current={step.key === next.key ? "step" : undefined}
            className={done[step.key] ? "done" : undefined}
          >
            <span>{step.label}</span>
            {done[step.key] && <Tag tone="ok">Xong</Tag>}
            {step.key === next.key && step.where !== "" && (
              <a href={hrefOf(step.where)}>{step.link}</a>
            )}
          </li>
        ))}
      </ol>
    </div>
  );
}

export function Groups() {
  const groups = useGroups();
  const queue = useQueue();
  const sessions = useSessions();
  const profiles = useProfiles();
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [adding, setAdding] = useState(false);
  const [assigning, setAssigning] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [dialog, setDialog] = useState<"profiles" | "schedule" | "config" | null>(null);
  const [problem, setProblem] = useState<string | null>(null);

  const paused = queue.data?.paused ?? false;
  const rows = groups.data ?? [];
  const chosen = rows.filter((group) => selected.has(group.id));
  const allSelected = rows.length > 0 && chosen.length === rows.length;

  const run = useAction(
    async () => {
      setProblem(null);
      try {
        await api.post("/runs", { group_ids: chosen.map((group) => group.id) });
        setSelected(new Set());
      } catch (error) {
        setProblem(error instanceof ApiError ? error.message : "Không chạy được");
      }
    },
    ["groups", "queue"],
  );
  const remove = useAction(
    async () => {
      setProblem(null);
      try {
        await api.post("/groups/remove", { group_ids: chosen.map((group) => group.id) });
        setSelected(new Set());
      } catch (error) {
        setProblem(error instanceof ApiError ? error.message : "Không xóa được");
      }
      setDeleting(false);
    },
    ["groups", "setup"],
  );

  const switchTo = useAction(
    async (enabled: boolean) => {
      setProblem(null);
      try {
        await api.post("/groups/enabled", { group_ids: chosen.map((group) => group.id), enabled });
      } catch (error) {
        setProblem(error instanceof ApiError ? error.message : "Không đổi được trạng thái nhóm");
      }
    },
    ["groups", "queue"],
  );

  const toggle = (id: string, on: boolean) => {
    const next = new Set(selected);
    if (on) next.add(id);
    else next.delete(id);
    setSelected(next);
  };

  const pausedIds = new Set((sessions.data ?? []).filter((s) => s.paused).map((s) => s.id));
  const configOf = (group: Group) => {
    const limits =
      group.own_limits ?? profiles.data?.find((p) => p.id === group.profile_id)?.limits ??
      profiles.data?.find((p) => p.is_default)?.limits;
    return (
      <>
        <div>{group.own_limits ? "Tự đặt riêng" : group.profile_name}</div>
        {limits && (
          <div className="muted">
            {limits.max_posts} bài · {Math.round(limits.step_seconds / 60)} phút
          </div>
        )}
      </>
    );
  };

  const stateOf = (group: Group) => {
    if (!group.enabled) return <Tag tone="mute">Đã tắt</Tag>;
    const current = queue.data?.running.find((r) => r.target_id === group.id);
    if (group.state === "RUNNING" && current) {
      const progress = current.progress;
      const text = current.stopping
        ? "Đang dừng"
        : progress
          ? progress.step === "COMMENTS"
            ? `Đang đọc bình luận: ${progress.comment_posts_done}/${progress.comment_posts_total} bài`
            : `Đang chạy: ${progress.posts_seen}/${progress.posts_limit} bài`
          : "Đang chạy";
      return <Tag tone="accent">{text}</Tag>;
    }
    if (group.state === "RUNNING") return <Tag tone="accent">Đang chạy</Tag>;
    if (group.state === "WAITING") return <Tag tone="warn">Đang chờ</Tag>;
    return <span className="muted">Rảnh</span>;
  };

  return (
    <section>
      <div className="page-head">
        <h1>Nhóm</h1>
        <div className="actions">
          <button type="button" onClick={() => setDialog("profiles")}>
            Bộ cấu hình
          </button>
          <button type="button" data-opens="schedule" onClick={() => setDialog("schedule")}>
            Đặt lịch
          </button>
          <button type="button" className="primary" onClick={() => setAdding(true)}>
            Thêm nhóm
          </button>
        </div>
      </div>
      <NextSteps />

      <div className="toolbar" role="toolbar" aria-label="Thao tác với nhóm đã chọn">
        <span className="muted">Đã chọn {chosen.length} nhóm</span>
        <button
          type="button"
          className="primary"
          disabled={chosen.length === 0 || run.isPending || paused}
          title={paused ? "Chạy ngầm đang tạm dừng" : undefined}
          onClick={() => run.mutate(undefined)}
        >
          Chạy ngay
        </button>
        <button
          type="button"
          disabled={chosen.length === 0 || switchTo.isPending}
          onClick={() => switchTo.mutate(true)}
        >
          Bật
        </button>
        <button
          type="button"
          disabled={chosen.length === 0 || switchTo.isPending}
          onClick={() => switchTo.mutate(false)}
        >
          Tắt
        </button>
        <button type="button" disabled={chosen.length === 0} onClick={() => setDialog("config")}>
          Cấu hình
        </button>
        <button type="button" disabled={chosen.length === 0} onClick={() => setAssigning(true)}>
          Đổi session
        </button>
        <button
          type="button"
          className="danger"
          disabled={chosen.length === 0}
          onClick={() => setDeleting(true)}
        >
          Xóa nhóm
        </button>
      </div>
      {queue.data?.problem && (
        <div role="alert" className="notice notice-bad">
          Chạy ngầm đang vướng lỗi: {queue.data.problem.message}
        </div>
      )}
      {problem && (
        <div role="alert" className="notice notice-bad">
          {problem}
        </div>
      )}

      <Table
        label="Danh sách nhóm"
        head={
          <>
            <th>
              <input
                type="checkbox"
                aria-label="Chọn tất cả nhóm"
                checked={allSelected}
                disabled={rows.length === 0}
                onChange={(event) =>
                  setSelected(event.target.checked ? new Set(rows.map((g) => g.id)) : new Set())
                }
              />
            </th>
            <th>Nhóm</th>
            <th>Session</th>
            <th>Cấu hình</th>
            <th>Bài đã lưu</th>
            <th>Mốc đọc gần nhất</th>
            <th>Trạng thái</th>
          </>
        }
      >
        {rows.map((group) => (
          <tr key={group.id}>
            <td>
              <input
                type="checkbox"
                aria-label={`Chọn nhóm ${group.name}`}
                checked={selected.has(group.id)}
                onChange={(event) => toggle(group.id, event.target.checked)}
              />
            </td>
            <td>
              <div>{group.name}</div>
              <div className="muted">
                ID {group.external_id} ·{" "}
                <a href={group.url} target="_blank" rel="noreferrer">
                  Mở trên Facebook
                </a>
              </div>
            </td>
            <td>
              {group.session_name ? (
                <>
                  {group.session_name}
                  {pausedIds.has(group.session_id ?? "") && " (tạm dừng)"}
                </>
              ) : (
                <Tag tone="bad">Chưa có session</Tag>
              )}
            </td>
            <td>{configOf(group)}</td>
            <td>{group.post_count}</td>
            <td>{group.mark ? formatTime(group.mark) : "Chưa đọc lần nào"}</td>
            <td>{stateOf(group)}</td>
          </tr>
        ))}
      </Table>
      {groups.isSuccess && rows.length === 0 && (
        <p className="empty">Chưa có nhóm nào. Bấm “Thêm nhóm” để dán địa chỉ hoặc chọn từ nhóm đã tham gia.</p>
      )}

      {adding && <AddGroups onClose={() => setAdding(false)} />}
      {dialog === "profiles" && <ProfilesDialog onClose={() => setDialog(null)} />}
      {dialog === "config" && <GroupConfig groups={chosen} onClose={() => setDialog(null)} />}
      {dialog === "schedule" && <ScheduleDialog onClose={() => setDialog(null)} />}
      {assigning && (
        <AssignSession
          groupIds={chosen.map((group) => group.id)}
          onClose={() => setAssigning(false)}
        />
      )}
      {deleting && (
        <Confirm
          title="Xóa nhóm"
          confirmLabel="Xóa"
          busy={remove.isPending}
          onCancel={() => setDeleting(false)}
          onConfirm={() => remove.mutate(undefined)}
        >
          <p>
            Xóa {chosen.length} nhóm khỏi danh sách. Bài đã lưu được giữ; thêm lại nhóm thì nối với
            dữ liệu cũ.
          </p>
        </Confirm>
      )}
    </section>
  );
}
