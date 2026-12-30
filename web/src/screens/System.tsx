import { useEffect, useState } from "react";
import { ApiError, api } from "../api/client";
import { formatBytes } from "../format";
import { useRoute } from "../route";
import { useAction, useDisk, useSystem } from "../api/queries";
import { BrowserPicker } from "../components/BrowserPicker";
import { DataFolder } from "./DataFolder";
import { WindowsTask } from "./pending/WindowsTask";
import { WorkerLimits } from "./pending/WorkerLimits";
import { Worker } from "./system/Worker";

export function System() {
  const system = useSystem();
  const [, go] = useRoute();
  const [headed, setHeaded] = useState(false);
  const [logDays, setLogDays] = useState("90");
  const disk = useDisk();
  const [loaded, setLoaded] = useState(false);
  const [saved, setSaved] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);

  useEffect(() => {
    if (system.data && !loaded) {
      setHeaded(system.data.headed_crawl);
      setLogDays(String(system.data.log_days));
      setLoaded(true);
    }
  }, [system.data, loaded]);

  const save = useAction(
    async () => {
      setProblem(null);
      setSaved(false);
      try {
        await api.put("/system", {
          browser_path: system.data?.browser_path ?? null,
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

  const data = system.data;

  return (
    <section>
      <div className="page-head">
        <h1>Hệ thống</h1>
        <button type="button" onClick={() => go("thiet-lap")}>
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
        <BrowserPicker />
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
          Khi ổ đĩa còn dưới 1 GB, app nhắc ở màn hình Tổng quan. Bản này chưa tải ảnh và video.
        </p>
        <div className="actions left">
          <button type="button" onClick={() => void disk.refetch()}>
            Đọc lại
          </button>
        </div>
      </div>
      <Worker />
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
          <DataFolder system={data} />
        </div>
      )}
    </section>
  );
}
