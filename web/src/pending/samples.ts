/** Made-up values for screens that have no real data yet. Every name starts with "Ví dụ:". */
export const SAMPLE_SESSIONS = ["Ví dụ: session-a", "Ví dụ: session-b"];
export const SAMPLE_GROUPS = [
  "Ví dụ: Việc làm IT Hà Nội",
  "Ví dụ: Cộng đồng Python Việt Nam",
  "Ví dụ: Chợ đồ cũ Quận 1",
];

declare global {
  interface Window {
    __SAMPLE_NAMES__?: string[];
  }
}
// The browser tests check that none of these names shows on a live screen.
window.__SAMPLE_NAMES__ = [...SAMPLE_SESSIONS, ...SAMPLE_GROUPS];

export interface SampleDay {
  day: string;
  fresh: number;
  changed: number;
  same: number;
  total: number;
  comments: number;
  files: number;
}

export const SAMPLE_DAYS: SampleDay[] = [
  { day: "23/12", fresh: 18, changed: 6, same: 40, total: 1210, comments: 52, files: 14 },
  { day: "24/12", fresh: 22, changed: 4, same: 44, total: 1232, comments: 61, files: 19 },
  { day: "25/12", fresh: 9, changed: 2, same: 51, total: 1241, comments: 30, files: 6 },
  { day: "26/12", fresh: 25, changed: 8, same: 39, total: 1266, comments: 70, files: 21 },
  { day: "27/12", fresh: 31, changed: 5, same: 47, total: 1297, comments: 88, files: 27 },
  { day: "28/12", fresh: 14, changed: 7, same: 55, total: 1311, comments: 43, files: 11 },
  { day: "29/12", fresh: 20, changed: 3, same: 42, total: 1331, comments: 57, files: 16 },
];

export const SAMPLE_ATTENTION = [
  {
    problem: `${SAMPLE_SESSIONS[0]} cần xác minh`,
    impact: "Các nhóm dùng session này không chạy được",
    action: "Xác minh",
  },
  {
    problem: `${SAMPLE_GROUPS[2]} chưa có session`,
    impact: "Nhóm này không được quét",
    action: "Chọn session",
  },
  {
    problem: "3 file ảnh bị lỗi tải",
    impact: "Bài vẫn được lưu, thiếu file đính kèm",
    action: "Thử lại",
  },
];

export const SAMPLE_UPCOMING = [
  { group: SAMPLE_GROUPS[0], kind: "Quét bài mới", at: "09:00" },
  { group: SAMPLE_GROUPS[1], kind: "Quét hoạt động gần đây", at: "11:30" },
  { group: SAMPLE_GROUPS[2], kind: "Quét bài mới", at: "13:00" },
];

export const SAMPLE_FAILED_FILES = [
  { group: SAMPLE_GROUPS[0], file: "Ảnh 1", reason: "Hết thời gian tải", tries: 2 },
  { group: SAMPLE_GROUPS[0], file: "Video 1", reason: "Ổ đĩa gần đầy", tries: 1 },
  { group: SAMPLE_GROUPS[1], file: "Ảnh 2", reason: "Địa chỉ file đã hết hạn", tries: 3 },
];

export const SAMPLE_BY_GROUP = SAMPLE_GROUPS.map((name, index) => ({
  name,
  fresh: 40 - index * 11,
  changed: 9 - index * 3,
  same: 120 - index * 30,
  total: 600 - index * 150,
}));

export const SAMPLE_BY_SESSION = SAMPLE_SESSIONS.map((name, index) => ({
  name,
  groups: 2 - index,
  fresh: 70 - index * 40,
  changed: 14 - index * 8,
  same: 190 - index * 120,
  total: 900 - index * 400,
}));
