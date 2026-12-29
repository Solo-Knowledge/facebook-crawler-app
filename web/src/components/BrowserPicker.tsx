import { useEffect, useState } from "react";
import { ApiError, api } from "../api/client";
import {
  startOperation,
  useAction,
  useBrowsers,
  useInvalidate,
  useOperation,
  useSystem,
} from "../api/queries";

/** Chooses, opens and saves the browser path; used by the System screen and the setup. */
export function BrowserPicker({ onSaved }: { onSaved?: () => void }) {
  const system = useSystem();
  const browsers = useBrowsers();
  const invalidate = useInvalidate();
  const [path, setPath] = useState("");
  const [loaded, setLoaded] = useState(false);
  const [operationId, setOperationId] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const operation = useOperation(operationId);
  const status = operation.data?.status;

  useEffect(() => {
    if (system.data && !loaded) {
      setPath(system.data.browser_path ?? "");
      setLoaded(true);
    }
  }, [system.data, loaded]);

  // A test that ends may have recorded the path as opened: the setup reads that again.
  useEffect(() => {
    if (status && status !== "RUNNING") void invalidate("setup");
  }, [status]);

  const test = useAction(async () => {
    setProblem(null);
    try {
      setOperationId((await startOperation("/browsers/test", { path })).id);
    } catch (error) {
      setProblem(error instanceof ApiError ? error.message : "Không mở thử được");
    }
  });
  const save = useAction(
    async () => {
      const current = system.data;
      if (!current) return;
      setProblem(null);
      setSaved(false);
      try {
        await api.put("/system", {
          browser_path: path.trim() === "" ? null : path.trim(),
          headed_crawl: current.headed_crawl,
          log_days: current.log_days,
        });
        setSaved(true);
        onSaved?.();
      } catch (error) {
        setProblem(error instanceof ApiError ? error.message : "Không lưu được");
      }
    },
    ["system", "setup", "sessions"],
  );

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
            setSaved(false);
          }}
          placeholder="Ví dụ: C:\Program Files\Google\Chrome\Application\chrome.exe"
        />
      </div>
      <div className="actions left">
        <button type="button" disabled={path.trim() === "" || testing} onClick={() => test.mutate(undefined)}>
          Mở thử
        </button>
        <button
          type="button"
          disabled={!loaded || save.isPending}
          onClick={() => save.mutate(undefined)}
        >
          Lưu trình duyệt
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
          {operation.data.message}
        </p>
      )}
      {problem && (
        <p role="alert" className="notice notice-bad">
          {problem}
        </p>
      )}
      {saved && (
        <p role="status" className="notice notice-ok">
          Đã lưu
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
              onClick={() => setPath(browser.path)}
            >
              Dùng
            </button>
          </li>
        ))}
      </ul>
      {browsers.data && (
        <p className="muted">
          Phiên bản trình duyệt app hỗ trợ: {browsers.data.supported_version}. App chỉ dùng trình
          duyệt sau khi bạn chọn. Đổi trình duyệt thì mọi session chuyển sang “Chưa kiểm tra”.
        </p>
      )}
    </div>
  );
}
