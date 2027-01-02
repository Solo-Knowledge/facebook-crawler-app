import { useEffect, useState } from "react";
import { ApiError, api } from "../../api/client";
import { useAction, useQueue, useSystem } from "../../api/queries";

const valid = (text: string) => /^\d+$/.test(text) && Number(text) >= 1 && Number(text) <= 10;

/** How many browsers run at once, and when it is safe to replace the app folder. */
export function Worker() {
  const system = useSystem();
  const queue = useQueue();
  const [count, setCount] = useState("2");
  const [loaded, setLoaded] = useState(false);
  const [saved, setSaved] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);

  useEffect(() => {
    if (system.data && !loaded) {
      setCount(String(system.data.max_browsers));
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
          headed_crawl: system.data?.headed_crawl ?? false,
          max_browsers: Number(count),
        });
        setSaved(true);
      } catch (error) {
        setProblem(error instanceof ApiError ? error.message : "Không lưu được");
      }
    },
    ["system"],
  );

  const data = queue.data;
  const idle = data !== undefined && data.paused && data.running.length === 0 && !data.worker_seen;
  return (
    <div className="panel" aria-label="Chạy ngầm">
      <h2>Chạy ngầm</h2>
      <div className="field">
        <label htmlFor="max-browsers">Số trình duyệt chạy cùng lúc (1 đến 10)</label>
        <input
          id="max-browsers"
          type="number"
          min={1}
          max={10}
          value={count}
          onChange={(event) => setCount(event.target.value)}
        />
      </div>
      {!valid(count) && (
        <p role="alert" className="notice notice-bad">
          Số trình duyệt phải từ 1 đến 10.
        </p>
      )}
      {problem && (
        <p role="alert" className="notice notice-bad">
          {problem}
        </p>
      )}
      {saved && (
        <p role="status" className="notice notice-ok">
          Đã lưu số trình duyệt
        </p>
      )}
      <div className="actions left">
        <button
          type="button"
          disabled={!loaded || !valid(count) || save.isPending}
          onClick={() => save.mutate(undefined)}
        >
          Lưu số trình duyệt
        </button>
      </div>
      {data && (
        <p className="muted">
          {idle
            ? "Không còn lượt nào chạy. Bây giờ có thể đóng app và thay thư mục app."
            : "Muốn thay thư mục app thì tạm dừng tất cả trước."}
        </p>
      )}
    </div>
  );
}
