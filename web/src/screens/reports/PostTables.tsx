import type { Report } from "../../api/queries";
import { Table } from "../../components/Table";
import { formatDay } from "../../format";

type Counts = Report["groups"][number]["counts"];

const COUNTS_HEAD = (
  <>
    <th>Mới</th>
    <th>Cũ, có thay đổi</th>
    <th>Cũ, không đổi</th>
    <th>Tổng cộng</th>
  </>
);

function CountCells({ counts }: { counts: Counts }) {
  return (
    <>
      <td>{counts.new}</td>
      <td>{counts.changed}</td>
      <td>{counts.unchanged}</td>
      <td>{counts.total}</td>
    </>
  );
}

export function PostTables({ report }: { report: Report }) {
  return (
    <>
      <h2>Theo ngày</h2>
      <Table
        label="Báo cáo theo ngày"
        head={
          <>
            <th>Ngày</th>
            {COUNTS_HEAD}
            <th>Bình luận mới</th>
          </>
        }
      >
        {/* Newest first; the API keeps the days in time order. */}
        {[...report.days].reverse().map((d) => (
          <tr key={d.day}>
            <td>{formatDay(d.day)}</td>
            <CountCells counts={d.counts} />
            <td>{d.counts.comments_new ?? "Không tách được theo session"}</td>
          </tr>
        ))}
      </Table>

      <h2>Theo nhóm</h2>
      <Table
        label="Báo cáo theo nhóm"
        head={
          <>
            <th>Nhóm</th>
            {COUNTS_HEAD}
          </>
        }
      >
        {report.groups.map((g) => (
          <tr key={g.target_id}>
            <td>{g.removed ? `${g.name} (đã xóa)` : g.name}</td>
            <CountCells counts={g.counts} />
          </tr>
        ))}
      </Table>

      <h2>Theo session</h2>
      <Table
        label="Báo cáo theo session"
        head={
          <>
            <th>Session</th>
            <th>Nhóm</th>
            {COUNTS_HEAD}
          </>
        }
      >
        {report.sessions.map((s) => (
          <tr key={s.session_id}>
            <td>{s.name}</td>
            <td>{s.group_count}</td>
            <CountCells counts={s.counts} />
          </tr>
        ))}
      </Table>
    </>
  );
}
