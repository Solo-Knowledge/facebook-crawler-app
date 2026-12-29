import { useEffect, useState } from "react";
import { ApiError, api } from "../api/client";
import { formatBytes } from "../format";
import {
  startOperation,
  useAction,
  useBrowsers,
  useDisk,
  useOperation,
  useSystem,
} from "../api/queries";
import { SetupWizard } from "./pending/SetupWizard";
import { WindowsTask } from "./pending/WindowsTask";
import { WorkerLimits } from "./pending/WorkerLimits";

export function System() {
  const system = useSystem();
  const browsers = useBrowsers();
  const [path, setPath] = useState("");
  const [headed, setHeaded] = useState(false);
  const [logDays, setLogDays] = useState("90");
  const disk = useDisk();
  const [loaded, setLoaded] = useState(false);
  const [operationId, setOperationId] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const [wizard, setWizard] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const operation = useOperation(operationId);

  useEffect(() => {
    if (system.data && !loaded) {
      setPath(system.data.browser_path ?? "");
      setHeaded(system.data.headed_crawl);
      setLogDays(String(system.data.log_days));
      setLoaded(true);
    }
  }, [system.data, loaded]);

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
      setProblem(null);
      setSaved(false);
      try {
        await api.put("/system", {
          browser_path: path.trim() === "" ? null : path.trim(),
          headed_crawl: headed,
          log_days: Number(logDays),
        });
        setSaved(true);
      } catch (error) {
        setProblem(error instanceof ApiError ? error.message : "Không lưu được");
      }
    },
    ["system", "setup", "sessions"],
  );

  const openLogs = useAction(async () => {
    setProblem(null);
    try {
      await api.post("/system/open-logs");
    } catch (error) {
      setProblem(error instanceof ApiError ? error.message : "Không mở được thư mục nhật ký");
    }
  });
  const daysValid = /^\d+$/.test(logDays) && Number(logDays) >= 1 && Number(logDays) <= 3650;

  const testing = operation.data?.status === "RUNNING";
  const data = system.data;

  return (
    <section>
      <div className="page-head">
        <h1>Hệ thống</h1>
        <button type="button" data-opens="setup-wizard" onClick={() => setWizard(true)}>
          Thiết lập lần đầu
        </button>
      </div>
      <div className="panel">
        <h2>Kết nối</h2>
        <p className="muted">
          Kết nối SQL Server, PostgreSQL và MinIO: dành cho bản chạy trên server.
        </p>
      </div>

      <div className="panel">
        <h2>Trình duyệt</h2>
        <div className="field">
          <label htmlFor="browser-path">Đường dẫn trình duyệt</label>
          <input
            id="browser-path"
            type="text"
            value={path}
            onChange={(event) => setPath(event.target.value)}
            placeholder="Ví dụ: C:\Program Files\Google\Chrome\Application\chrome.exe"
          />
        </div>
        <div className="actions left">
          <button type="button" disabled={path.trim() === "" || testing} onClick={() => test.mutate(undefined)}>
            Mở thử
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

      <div className="panel">
        <h2>Khi chạy</h2>
        <label className="inline">
          <input
            type="checkbox"
            checked={headed}
            onChange={(event) => setHeaded(event.target.checked)}
          />
          Hiện cửa sổ khi crawl
        </label>
        <p className="muted">
          Giới hạn mỗi lượt crawl nay đặt riêng cho từng nhóm: vào màn hình Nhóm, mục “Bộ cấu
          hình”.
        </p>
      </div>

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
      <div className="actions left">
        <button
          type="button"
          className="primary"
          disabled={!loaded || save.isPending || !daysValid}
          onClick={() => save.mutate(undefined)}
        >
          Lưu thay đổi
        </button>
      </div>

      <div className="panel">
        <h2>Nhật ký</h2>
        <div className="field">
          <label htmlFor="log-days">Giữ nhật ký (ngày)</label>
          <input
            id="log-days"
            type="number"
            min={1}
            max={3650}
            value={logDays}
            onChange={(event) => setLogDays(event.target.value)}
          />
        </div>
        {!daysValid && (
          <p role="alert" className="notice notice-bad">
            Số ngày phải từ 1 đến 3650.
          </p>
        )}
        <div className="actions left">
          <button type="button" onClick={() => openLogs.mutate(undefined)}>
            Mở thư mục nhật ký
          </button>
        </div>
      </div>

      <WindowsTask />
      <div className="panel">
        <h2>Ổ đĩa</h2>
        {disk.data ? (
          <dl className="facts">
            <dt>Còn trống</dt>
            <dd>
              {formatBytes(disk.data.free_bytes)} trên {formatBytes(disk.data.total_bytes)}
            </dd>
            <dt>App đang dùng</dt>
            <dd>{formatBytes(disk.data.used_bytes)}</dd>
          </dl>
        ) : (
          <p className="muted">Đang đọc dung lượng…</p>
        )}
        <p className="muted">
          Khi ổ đĩa còn dưới 1 GB, app ngừng tải ảnh và video; việc đọc nội dung vẫn tiếp tục.
        </p>
        <div className="actions left">
          <button type="button" onClick={() => void disk.refetch()}>
            Đọc lại
          </button>
        </div>
      </div>
      <WorkerLimits />

      {data && (
        <div className="panel">
          <h2>Nơi lưu dữ liệu</h2>
          <dl className="facts">
            <dt>Thư mục dữ liệu</dt>
            <dd>{data.data_dir}</dd>
            <dt>Cơ sở dữ liệu</dt>
            <dd>
              {data.database_kind}
              {data.database_path ? `: ${data.database_path}` : ""}
            </dd>
          </dl>
        </div>
      )}
      {wizard && <SetupWizard onClose={() => setWizard(false)} />}
    </section>
  );
}
