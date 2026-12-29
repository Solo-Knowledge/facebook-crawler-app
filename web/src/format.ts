const ZONE = "Asia/Ho_Chi_Minh";
const stamp = new Intl.DateTimeFormat("en-GB", {
  timeZone: ZONE,
  day: "2-digit",
  month: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
  hour12: false,
});

/** Time to show, always in Vietnam time; storage is UTC. */
export function formatTime(iso: string | null | undefined): string {
  if (!iso) return "Chưa có";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "Chưa có";
  const part = Object.fromEntries(stamp.formatToParts(date).map((p) => [p.type, p.value]));
  return `${part.hour}:${part.minute} ${part.day}/${part.month}`;
}

export function formatDuration(start: string, end: string | null): string {
  if (!end) return "đang chạy";
  const seconds = Math.max(0, Math.round((Date.parse(end) - Date.parse(start)) / 1000));
  if (seconds < 60) return `${seconds} giây`;
  return `${Math.round(seconds / 60)} phút`;
}

export const SESSION_STATUS: Record<string, { text: string; tone: Tone }> = {
  READY: { text: "Sẵn sàng", tone: "ok" },
  LOGIN_REQUIRED: { text: "Cần đăng nhập", tone: "bad" },
  CHALLENGED: { text: "Cần xác minh", tone: "warn" },
  UNCHECKED: { text: "Chưa kiểm tra", tone: "mute" },
};

export type Tone = "ok" | "warn" | "bad" | "mute" | "accent";

export const RESULT_TONE: Record<string, Tone> = {
  FIRST: "ok",
  COMPLETE: "ok",
  PARTIAL: "warn",
  FAILED: "bad",
  STOPPED: "mute",
  INTERRUPTED: "warn",
};

export const CHANGE_TEXT: Record<string, { text: string; tone: Tone }> = {
  NEW: { text: "Mới", tone: "ok" },
  CHANGED: { text: "Có thay đổi", tone: "accent" },
  UNCHANGED: { text: "Không đổi", tone: "mute" },
};

export function excerpt(text: string | null, max = 120): string {
  if (!text) return "(không có nội dung)";
  return text.length > max ? `${text.slice(0, max)}…` : text;
}
