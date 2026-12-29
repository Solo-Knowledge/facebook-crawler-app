import { useEffect, useState } from "react";
import { ApiError, api } from "../api/client";
import {
  startOperation,
  useAction,
  useBrowsers,
  useOperation,
  useSystem,
  type SystemInfo,
} from "../api/queries";
import { Connections } from "./pending/Connections";
import { Disk } from "./pending/Disk";
import { SetupWizard } from "./pending/SetupWizard";
import { WindowsTask } from "./pending/WindowsTask";
import { WorkerLimits } from "./pending/WorkerLimits";

type Limits = SystemInfo["limits"];

const LIMIT_LABELS: [keyof Limits, string][] = [
  ["max_posts", "Số bài tối đa mỗi lượt"],
  ["max_scrolls", "Số lần cuộn tối đa"],
  ["max_comments_per_post", "Số bình luận tối đa mỗi bài"],
  ["comment_posts", "Số bài đọc bình luận"],
  ["step_seconds", "Thời gian tối đa mỗi bước (giây)"],
];

export function System() {
  const system = useSystem();
  const browsers = useBrowsers();
  const [path, setPath] = useState("");
  const [headed, setHeaded] = useState(false);
  const [limits, setLimits] = useState<Limits | null>(null);
  const [operationId, setOperationId] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const [wizard, setWizard] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const operation = useOperation(operationId);

  useEffect(() => {
    if (system.data && limits === null) {
      setPath(system.data.browser_path ?? "");
      setHeaded(system.data.headed_crawl);
      setLimits(system.data.limits);
    }
  }, [system.data, limits]);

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
          limits,
        });
        setSaved(true);
      } catch (error) {
        setProblem(error instanceof ApiError ? error.message : "Không lưu được");
      }
    },
    ["system", "setup", "sessions"],
  );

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
      <Connections />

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
        <h3>Giới hạn mỗi lượt (áp dụng cho mọi nhóm)</h3>
        <div className="grid">
          {limits &&
            LIMIT_LABELS.map(([key, label]) => (
              <div className="field" key={key}>
                <label htmlFor={`limit-${key}`}>{label}</label>
                <input
                  id={`limit-${key}`}
                  type="number"
                  min={key === "comment_posts" ? 0 : 1}
                  value={limits[key]}
                  onChange={(event) =>
                    setLimits({ ...limits, [key]: Number(event.target.value) })
                  }
                />
              </div>
            ))}
        </div>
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
          disabled={limits === null || save.isPending}
          onClick={() => save.mutate(undefined)}
        >
          Lưu thay đổi
        </button>
      </div>

      <WindowsTask />
      <Disk />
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
