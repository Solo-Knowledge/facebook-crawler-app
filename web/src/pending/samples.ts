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
