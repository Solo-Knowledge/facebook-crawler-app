import type { Route } from "../route";

export type PendingKey =
  | "overview"
  | "cookie-import"
  | "session-pause"
  | "group-toggle"
  | "crawl-profiles"
  | "schedule"
  | "upcoming"
  | "failed-files"
  | "backfill"
  | "reports"
  | "connections"
  | "windows-task"
  | "disk"
  | "worker-limits"
  | "setup-wizard"
  | "worker";

/** The one place that says what is not built yet, and on which screen it shows. */
export const PENDING: Record<PendingKey, { title: string; where: Route }> = {
  overview: { title: "Tổng quan", where: "tong-quan" },
  "cookie-import": { title: "Nhập cookie từ file hoặc thư mục", where: "session" },
  "session-pause": { title: "Tạm dừng session", where: "session" },
  "group-toggle": { title: "Bật hoặc tắt nhóm", where: "nhom" },
  "crawl-profiles": { title: "Bộ cấu hình", where: "nhom" },
  schedule: { title: "Lịch và giới hạn của nhóm", where: "nhom" },
  upcoming: { title: "Lượt chạy sắp tới", where: "luot-chay" },
  "failed-files": { title: "File ảnh và video bị lỗi", where: "luot-chay" },
  backfill: { title: "Lấy bài cũ", where: "luot-chay" },
  reports: { title: "Báo cáo", where: "bao-cao" },
  connections: { title: "Kết nối database và MinIO", where: "he-thong" },
  "windows-task": { title: "Tác vụ Windows", where: "he-thong" },
  disk: { title: "Ổ đĩa", where: "he-thong" },
  "worker-limits": { title: "Giới hạn chạy ngầm", where: "he-thong" },
  "setup-wizard": { title: "Thiết lập lần đầu", where: "he-thong" },
  worker: { title: "Trạng thái chạy ngầm", where: "nhom" },
};

declare global {
  interface Window {
    __PENDING__?: typeof PENDING;
  }
}

// The browser tests walk this table to reach every pending feature.
window.__PENDING__ = PENDING;
