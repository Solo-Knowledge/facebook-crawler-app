import { useState } from "react";
import { ApiError, api, type Schemas } from "../../api/client";
import {
  startOperation,
  useAction,
  useOperation,
  useSessions,
} from "../../api/queries";
import { Dialog } from "../../components/Dialog";
import { Tabs } from "../../components/Tabs";

const TABS = [
  { id: "urls", label: "Dán địa chỉ" },
  { id: "joined", label: "Chọn từ nhóm đã tham gia" },
];

/** Adds groups for one session: pasted addresses, or groups the account has joined. */
export function AddGroups({
  initialSession,
  onClose,
}: {
  initialSession?: string;
  onClose: () => void;
}) {
  const sessions = useSessions();
  const [sessionId, setSessionId] = useState(initialSession ?? "");
  const [tab, setTab] = useState("urls");
  const [text, setText] = useState("");
  const [operationId, setOperationId] = useState<string | null>(null);
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [problem, setProblem] = useState<string | null>(null);
  const operation = useOperation(operationId);

  const list = sessions.data ?? [];
  const chosen = sessionId || list[0]?.id || "";
  const found = operation.data?.joined ?? [];
  const scanning = operation.data?.status === "RUNNING";

  const scan = useAction(async () => {
    setProblem(null);
    setPicked(new Set());
    try {
      setOperationId((await startOperation(`/sessions/${chosen}/joined-groups`)).id);
    } catch (error) {
      setProblem(error instanceof ApiError ? error.message : "Không quét được");
    }
  });

  const add = useAction(
    async () => {
      setProblem(null);
      const body =
        tab === "urls"
          ? { session_id: chosen, urls: text.split(/\r?\n/), joined: [] }
          : {
              session_id: chosen,
              urls: [],
              joined: found.filter((group) => picked.has(group.external_id)),
            };
      try {
        const { added } = await api.post<Schemas["AddedOut"]>("/groups", body);
        if (added > 0) onClose();
        else
          setProblem(
            "Các nhóm này đã có trong danh sách và giữ nguyên session. Muốn dùng session khác, hãy chọn nhóm rồi bấm “Đổi session”.",
          );
      } catch (error) {
        setProblem(error instanceof ApiError ? error.message : "Không thêm được");
      }
    },
    ["groups", "setup", "sessions"],
  );

  const ready = chosen !== "" && (tab === "urls" ? text.trim() !== "" : picked.size > 0);

  return (
    <Dialog title="Thêm nhóm" onClose={onClose} wide>
      <div className="field">
        <label htmlFor="add-session">Session</label>
        <select
          id="add-session"
          value={chosen}
          onChange={(event) => {
            setSessionId(event.target.value);
            setOperationId(null);
          }}
        >
          {list.map((session) => (
            <option key={session.id} value={session.id}>
              {session.name}
            </option>
          ))}
        </select>
        <span className="muted">Nhóm sẽ được đọc bằng session này.</span>
      </div>
      {sessions.isSuccess && list.length === 0 && (
        <p className="notice notice-warn">Chưa có session nào; hãy đăng nhập một session trước.</p>
      )}

      <Tabs tabs={TABS} active={tab} onChange={setTab}>
        {tab === "urls" ? (
          <div className="field">
            <label htmlFor="add-urls">Địa chỉ nhóm (mỗi dòng một địa chỉ)</label>
            <textarea
              id="add-urls"
              rows={5}
              value={text}
              placeholder="https://www.facebook.com/groups/…"
              onChange={(event) => setText(event.target.value)}
            />
          </div>
        ) : (
          <div>
            <button
              type="button"
              disabled={scanning || chosen === ""}
              onClick={() => scan.mutate(undefined)}
            >
              Quét nhóm đã tham gia
            </button>
            {scanning && <p className="muted">Đang quét, có thể mất vài phút…</p>}
            {operation.data?.status === "FAILED" && (
              <p role="alert" className="notice notice-bad">
                {operation.data.message}
              </p>
            )}
            {operation.data?.status === "DONE" && (
              <>
                {operation.data.complete === false && (
                  <p role="alert" className="notice notice-warn">
                    Danh sách chưa đầy đủ. Hãy dán địa chỉ các nhóm còn thiếu ở thẻ “Dán địa chỉ”.
                  </p>
                )}
                <p className="muted">{operation.data.message}</p>
                <ul className="check-list">
                  {found.map((group) => (
                    <li key={group.external_id}>
                      <label>
                        <input
                          type="checkbox"
                          aria-label={group.name ?? group.external_id}
                          checked={picked.has(group.external_id)}
                          onChange={(event) => {
                            const next = new Set(picked);
                            if (event.target.checked) next.add(group.external_id);
                            else next.delete(group.external_id);
                            setPicked(next);
                          }}
                        />
                        <span>{group.name ?? group.external_id}</span>
                        <span className="muted">ID {group.external_id}</span>
                      </label>
                    </li>
                  ))}
                </ul>
              </>
            )}
          </div>
        )}
      </Tabs>

      {problem && (
        <p role="alert" className="notice notice-bad">
          {problem}
        </p>
      )}
      <div className="actions">
        <button type="button" onClick={onClose}>
          Hủy
        </button>
        <button
          type="button"
          className="primary"
          disabled={!ready || add.isPending}
          onClick={() => add.mutate(undefined)}
        >
          Thêm
        </button>
      </div>
    </Dialog>
  );
}
