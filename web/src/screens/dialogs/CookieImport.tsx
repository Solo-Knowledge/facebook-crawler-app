import { useRef, useState } from "react";
import { ApiError, type Schemas } from "../../api/client";
import { startOperation, useAction, useOperation } from "../../api/queries";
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
  const operation = useOperation(operationId);
  const filesInput = useRef<HTMLInputElement>(null);
  const folderInput = useRef<HTMLInputElement>(null);
  const running = operation.data?.status === "RUNNING";
  const results: Schemas["ImportedOut"][] = operation.data?.imports ?? [];

  const send = useAction(
    async (picked: File[]) => {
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
        setOperationId(
          (await startOperation("/sessions/import-cookies", { files })).id,
        );
      } catch (error) {
        setProblem(
          error instanceof ApiError
            ? error.message
            : "Không đọc được file đã chọn",
        );
      }
    },
    ["sessions", "setup"],
  );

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
            const picked = Array.from(event.target.files ?? []).filter((file) =>
              file.name.toLowerCase().endsWith(".txt"),
            );
            event.target.value = "";
            send.mutate(picked);
          }}
        />
      </div>
      <p className="muted">App không giữ bản sao file cookie.</p>
      {running && <p role="status">Đang nhập…</p>}
      {problem && <p role="alert">{problem}</p>}
      {operation.data && !running && operation.data.imports == null && (
        <p role="alert">{operation.data.message}</p>
      )}
      {results.length > 0 && (
        <ul aria-label="Kết quả nhập">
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
