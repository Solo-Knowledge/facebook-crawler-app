import type { Report } from "../../api/queries";
import { Table } from "../../components/Table";
import { percent } from "../../format";

type Figures = Report["figures"];

const READING = [
  ["COMPLETE", "Đọc bài đầy đủ"],
  ["PARTIAL", "Đọc bài một phần"],
  ["FAILED", "Đọc bài lỗi"],
] as const;
const OWN_ROWS = [
  ["FIRST", "Lượt đầu tiên"],
  ["STOPPED", "Lượt bị dừng"],
  ["INTERRUPTED", "Lượt bị gián đoạn"],
] as const;

/** The share is of complete + partial + failed runs; first, stopped and interrupted are apart. */
function judged(results: Record<string, number>): number {
  return (results.COMPLETE ?? 0) + (results.PARTIAL ?? 0) + (results.FAILED ?? 0);
}

function commentText(results: Record<string, number>): string {
  const whole = judged(results);
  const part = (key: string, word: string) =>
    `${results[key] ?? 0} ${word} (${percent(results[key] ?? 0, whole)})`;
  return [part("COMPLETE", "đầy đủ"), part("PARTIAL", "một phần"), part("FAILED", "lỗi")].join(
    " / ",
  );
}

function seconds(value: number | null): string {
  if (value === null) return "Chưa có";
  return value < 60 ? `${value} giây` : `${Math.round(value / 60)} phút`;
}

export function Figures({ report }: { report: Report }) {
  const rows: [string, (f: Figures) => string][] = [
    ["Số lượt chạy", (f) => String(f.runs)],
    ...OWN_ROWS.map(([key, name]): [string, (f: Figures) => string] => [
      name,
      (f) => String(f.feed[key] ?? 0),
    ]),
    ...READING.map(([key, name]): [string, (f: Figures) => string] => [
      name,
      (f) => `${f.feed[key] ?? 0} (${percent(f.feed[key] ?? 0, judged(f.feed))})`,
    ]),
    ["Bình luận", (f) => commentText(f.comments)],
    ["Thời gian trung bình", (f) => seconds(f.average_seconds)],
    ["Lý do dừng nhiều nhất", (f) => f.top_reason_text ?? "Chưa có"],
  ];
  const unbuilt: [string, string][] = [
    ["Lượt trễ hơn 30 phút", report.late_runs === null ? "Chưa có lịch" : String(report.late_runs)],
    ["File mới", report.files_new === null ? "Chưa triển khai" : String(report.files_new)],
  ];
  return (
    <>
      <h2>Chỉ số vận hành</h2>
      <Table
        label="Chỉ số vận hành"
        head={
          <>
            <th>Chỉ số</th>
            <th>Kỳ này</th>
            <th>Kỳ trước</th>
          </>
        }
      >
        {rows.map(([name, show]) => (
          <tr key={name}>
            <td>{name}</td>
            <td>{show(report.figures)}</td>
            <td>{show(report.previous)}</td>
          </tr>
        ))}
        {unbuilt.map(([name, text]) => (
          <tr key={name}>
            <td>{name}</td>
            <td>{text}</td>
            <td>{text.startsWith("Chưa") ? text : "Chưa có"}</td>
          </tr>
        ))}
      </Table>
    </>
  );
}
