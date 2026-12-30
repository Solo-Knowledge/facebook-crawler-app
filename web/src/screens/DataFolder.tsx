import { useState } from "react";
import { ApiError, api } from "../api/client";
import { useAction, type SystemInfo } from "../api/queries";
import { Confirm } from "../components/Confirm";

/** Chooses another folder for the SQLite file; the app moves the data at its next start. */
export function DataFolder({ system }: { system: SystemInfo }) {
  const [folder, setFolder] = useState("");
  const [asking, setAsking] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);

  const move = useAction(
    async (useExisting: boolean) => {
      setProblem(null);
      setAsking(false);
      try {
        await api.put("/system/database", { folder, use_existing: useExisting });
        setFolder("");
      } catch (error) {
        if (error instanceof ApiError && error.code === "DATABASE_EXISTS") setAsking(true);
        else setProblem(error instanceof ApiError ? error.message : "Không đổi được nơi lưu");
      }
    },
    ["system"],
  );
  const cancel = useAction(async () => {
    setProblem(null);
    try {
      await api.del("/system/database");
    } catch (error) {
      setProblem(error instanceof ApiError ? error.message : "Không hủy được");
    }
  }, ["system"]);

  return (
    <div>
      {system.database_problem && (
        <p role="alert" className="notice notice-bad">
          {system.database_problem}
        </p>
      )}
      {system.next_database_path ? (
        <div role="status" className="notice notice-warn">
          <span>
            Hãy đóng app rồi mở lại để chuyển sang {system.next_database_path}. File cũ được giữ
            nguyên, app không tự xóa.
          </span>
          <button type="button" disabled={cancel.isPending} onClick={() => cancel.mutate(undefined)}>
            Hủy chuyển
          </button>
        </div>
      ) : (
        <>
          <div className="field">
            <label htmlFor="data-folder">Thư mục mới cho file SQLite</label>
            <input
              id="data-folder"
              type="text"
              value={folder}
              onChange={(event) => setFolder(event.target.value)}
              placeholder="Ví dụ: D:\DuLieu\FacebookCrawler"
            />
          </div>
          <div className="actions left">
            <button
              type="button"
              disabled={folder.trim() === "" || move.isPending}
              onClick={() => move.mutate(false)}
            >
              Đổi nơi lưu
            </button>
          </div>
        </>
      )}
      {problem && (
        <p role="alert" className="notice notice-bad">
          {problem}
        </p>
      )}
      <p className="muted">
        Bài, bình luận, nhóm và lượt chạy nằm trong file SQLite và được chép sang thư mục mới. Phiên
        đăng nhập, cài đặt và nhật ký vẫn ở thư mục dữ liệu của app.
      </p>
      {asking && (
        <Confirm
          title="Thư mục đã có dữ liệu"
          confirmLabel="Dùng file có sẵn"
          busy={move.isPending}
          onCancel={() => setAsking(false)}
          onConfirm={() => move.mutate(true)}
        >
          <p>
            Thư mục này đã có một file dữ liệu của app. Nếu dùng file đó, app sẽ hiện dữ liệu trong
            file có sẵn và <strong>không chép</strong> dữ liệu đang dùng sang. Muốn chép dữ liệu
            đang dùng, hãy hủy và chọn một thư mục khác.
          </p>
        </Confirm>
      )}
    </div>
  );
}
