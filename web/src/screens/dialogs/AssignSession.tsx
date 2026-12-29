import { useState } from "react";
import { ApiError, api } from "../../api/client";
import { useAction, useSessions } from "../../api/queries";
import { Dialog } from "../../components/Dialog";

/** Moves the chosen groups to another session. */
export function AssignSession({
  groupIds,
  onClose,
}: {
  groupIds: string[];
  onClose: () => void;
}) {
  const sessions = useSessions();
  const [sessionId, setSessionId] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const list = sessions.data ?? [];
  const chosen = sessionId || list[0]?.id || "";
  const assign = useAction(
    async () => {
      try {
        await api.post("/groups/assign", { group_ids: groupIds, session_id: chosen });
        onClose();
      } catch (error) {
        setProblem(error instanceof ApiError ? error.message : "Không đổi được session");
      }
    },
    ["groups", "sessions"],
  );
  return (
    <Dialog title="Đổi session" onClose={onClose}>
      <p>Đổi session cho {groupIds.length} nhóm đã chọn.</p>
      <div className="field">
        <label htmlFor="assign-session">Session mới</label>
        <select
          id="assign-session"
          value={chosen}
          onChange={(event) => setSessionId(event.target.value)}
        >
          {list.map((session) => (
            <option key={session.id} value={session.id}>
              {session.name}
            </option>
          ))}
        </select>
      </div>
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
          disabled={chosen === "" || assign.isPending}
          onClick={() => assign.mutate(undefined)}
        >
          Đổi session
        </button>
      </div>
    </Dialog>
  );
}
