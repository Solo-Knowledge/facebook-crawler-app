import { useEffect, useRef, useState } from "react";
import { ApiError, type Schemas } from "../../api/client";
import { startOperation, useAction, useInvalidate, useOperation } from "../../api/queries";
import { Dialog } from "../../components/Dialog";

/** Reads the chosen files in the page and sends their text once; nothing is kept after. */
async function readFiles(
  files: File[],
): Promise<{ name: string; content: string }[]> {
  return Promise.all(
    files.map(async (file) => ({
      name: file.webkitRelativePath || file.name,
      content: await file.text(),
    })),
  );
}

export function CookieImport({ onClose }: { onClose: () => void }) {
  const [operationId, setOperationId] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [skipped, setSkipped] = useState(0);
  const invalidate = useInvalidate();
  const operation = useOperation(operationId);
  const status = operation.data?.status;
  const filesInput = useRef<HTMLInputElement>(null);
  const folderInput = useRef<HTMLInputElement>(null);
  const running = status === "RUNNING";
  const results: Schemas["ImportedOut"][] = operation.data?.imports ?? [];
  const worked = results.filter((result) => result.ok).length;

  // Sessions exist only once the import has ended, long after it was started.
  useEffect(() => {
    if (status && status !== "RUNNING") void invalidate("sessions", "setup", "groups");
  }, [status]);

  const send = useAction(async (picked: File[]) => {
    setProblem(null);
    setOperationId(null);
    if (picked.length === 0) {
      setProblem("Thư mục này không có file .txt");
      return;
    }
    if (picked.length > 50) {
      setProblem("Chọn tối đa 50 file mỗi lần");
      return;
    }
    try {
      const files = await readFiles(picked);
      setOperationId((await startOperation("/sessions/import-cookies", { files })).id);
    } catch (error) {
      setProblem(error instanceof ApiError ? error.message : "Không đọc được file đã chọn");
    }
  });

  return (
    <Dialog title="Nhập cookie" onClose={onClose}>
      <div className="actions">
        <button
          type="button"
          disabled={running}
          onClick={() => filesInput.current?.click()}
        >
          Chọn file
        </button>
        <input
          ref={filesInput}
          type="file"
          multiple
          hidden
          disabled={running}
          onChange={(event) => {
            const picked = Array.from(event.target.files ?? []);
            event.target.value = "";
            setSkipped(0);
            send.mutate(picked);
          }}
        />
        <button
          type="button"
          disabled={running}
          onClick={() => folderInput.current?.click()}
        >
          Chọn thư mục
        </button>
        <input
          ref={folderInput}
          type="file"
          webkitdirectory=""
          hidden
          disabled={running}
          onChange={(event) => {
            const all = Array.from(event.target.files ?? []);
            const picked = all.filter((file) => file.name.toLowerCase().endsWith(".txt"));
            event.target.value = "";
            setSkipped(all.length - picked.length);
            send.mutate(picked);
          }}
        />
      </div>
      <p className="muted">App không giữ bản sao file cookie.</p>
      {running && <p role="status">Đang nhập…</p>}
      {problem && <p role="alert">{problem}</p>}
      {skipped > 0 && <p className="muted">Bỏ qua {skipped} file không phải .txt.</p>}
      {operation.data && !running && operation.data.imports == null && (
        <p role="alert">{operation.data.message}</p>
      )}
      {results.length > 0 && (
        <p
          role={worked > 0 ? "status" : "alert"}
          className={`notice notice-${worked === 0 ? "bad" : worked < results.length ? "warn" : "ok"}`}
        >
          {operation.data?.message}
          {worked === 0 && ". Không có session nào được tạo hay cập nhật; lý do ở từng file bên dưới."}
        </p>
      )}
      {results.length > 0 && (
        <ul aria-label="Kết quả nhập" className="import-results">
          {results.map((result, index) => (
            <li key={index} data-ok={result.ok}>
              {result.file}: {result.message}
            </li>
          ))}
        </ul>
      )}
    </Dialog>
  );
}
