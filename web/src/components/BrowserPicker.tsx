import { useEffect, useState } from "react";
import { ApiError } from "../api/client";
import {
  startOperation,
  useAction,
  useBrowsers,
  useInvalidate,
  useOperation,
  useSystem,
} from "../api/queries";

/** Chooses a browser and tries it; one that works is saved by the app. For System and setup. */
export function BrowserPicker() {
  const system = useSystem();
  const browsers = useBrowsers();
  const invalidate = useInvalidate();
  const [path, setPath] = useState("");
  const [loaded, setLoaded] = useState(false);
  const [operationId, setOperationId] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const operation = useOperation(operationId);
  const status = operation.data?.status;

  useEffect(() => {
    if (system.data && !loaded) {
      setPath(system.data.browser_path ?? "");
      setLoaded(true);
    }
  }, [system.data, loaded]);

  // A test that ends well has saved the path, and every session must be checked again.
  useEffect(() => {
    if (status && status !== "RUNNING") void invalidate("system", "setup", "sessions");
  }, [status]);

  const test = useAction(async () => {
    setProblem(null);
    try {
      setOperationId((await startOperation("/browsers/test", { path })).id);
    } catch (error) {
      setProblem(error instanceof ApiError ? error.message : "Không mở thử được");
    }
  });
  const testing = status === "RUNNING";
  return (
    <div>
      <div className="field">
        <label htmlFor="browser-path">Đường dẫn trình duyệt</label>
        <input
          id="browser-path"
          type="text"
          value={path}
          onChange={(event) => {
            setPath(event.target.value);
            setOperationId(null);
          }}
          placeholder="Ví dụ: C:\Program Files\Google\Chrome\Application\chrome.exe"
        />
      </div>
      <div className="actions left">
        <button
          type="button"
          className="primary"
          disabled={!loaded || path.trim() === "" || testing || test.isPending}
          onClick={() => test.mutate(undefined)}
        >
          Mở thử và lưu
        </button>
      </div>
      {testing && <p className="muted">Đang mở thử trình duyệt…</p>}
      {operation.data?.status === "FAILED" && (
        <p role="alert" className="notice notice-bad">
          {operation.data.message}
        </p>
      )}
      {operation.data?.status === "DONE" && (
        <p role="status" className="notice notice-ok">
          {operation.data.message}. Đã lưu trình duyệt này.
        </p>
      )}
      {problem && (
        <p role="alert" className="notice notice-bad">
          {problem}
        </p>
      )}
      <h3>Trình duyệt tìm thấy trên máy</h3>
      {browsers.data && browsers.data.browsers.length === 0 && (
        <p className="muted">Không tìm thấy Chrome, Edge hay Chromium nào; hãy nhập đường dẫn.</p>
      )}
      <ul className="check-list">
        {(browsers.data?.browsers ?? []).map((browser) => (
          <li key={browser.path}>
            <span>
              {browser.name} {browser.version ?? ""}
            </span>
            <span className="muted">{browser.path}</span>
            <button
              type="button"
              aria-label={`Dùng ${browser.name} tại ${browser.path}`}
              onClick={() => {
                setPath(browser.path);
                setOperationId(null);
              }}
            >
              Dùng
            </button>
          </li>
        ))}
      </ul>
      {browsers.data && (
        <p className="muted">
          App được làm với phiên bản {browsers.data.supported_version}. Phiên bản khác vẫn dùng được
          nếu mở thử thành công. Đổi trình duyệt thì mọi session chuyển sang “Chưa kiểm tra”.
        </p>
      )}
    </div>
  );
}
