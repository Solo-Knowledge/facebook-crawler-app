import { Table } from "../components/Table";
import { Pending } from "../pending/Pending";
import {
  SAMPLE_BY_GROUP,
  SAMPLE_BY_SESSION,
  SAMPLE_DAYS,
  SAMPLE_GROUPS,
  SAMPLE_SESSIONS,
} from "../pending/samples";

const COUNTS = (
  <>
    <th>Mới</th>
    <th>Cũ, có thay đổi</th>
    <th>Cũ, không đổi</th>
    <th>Tổng cộng</th>
  </>
);

export function Reports() {
  return (
    <section>
      <div className="page-head">
        <h1>Báo cáo</h1>
      </div>
      <Pending feature="reports" sample="page">
        <div className="panel toolbar">
          <label className="pfield">
            Từ ngày
            <input type="date" defaultValue="2026-12-23" />
          </label>
          <label className="pfield">
            Đến ngày
            <input type="date" defaultValue="2026-12-29" />
          </label>
          <label className="pfield">
            Nhóm
            <select defaultValue="">
              <option value="">Tất cả nhóm</option>
              {SAMPLE_GROUPS.map((name) => (
                <option key={name}>{name}</option>
              ))}
            </select>
          </label>
          <label className="pfield">
            Session
            <select defaultValue="">
              <option value="">Tất cả session</option>
              {SAMPLE_SESSIONS.map((name) => (
                <option key={name}>{name}</option>
              ))}
            </select>
          </label>
        </div>
        <p className="muted">
          Mỗi bài tính một lần mỗi ngày, theo thứ tự mới, có thay đổi, không đổi. Số của nhiều ngày
          là tổng các ngày.
        </p>

        <h2>Theo ngày</h2>
        <Table
          label="Báo cáo theo ngày"
          head={
            <>
              <th>Ngày</th>
              {COUNTS}
              <th>Bình luận mới</th>
              <th>File mới</th>
            </>
          }
        >
          {SAMPLE_DAYS.map((d, index) => (
            <tr key={d.day}>
              <td>{d.day}</td>
              <td>{d.fresh}</td>
              <td>{index === 0 ? "Không có dữ liệu" : d.changed}</td>
              <td>{index === 0 ? "Không có dữ liệu" : d.same}</td>
              <td>{d.total}</td>
              <td>{d.comments}</td>
              <td>{d.files}</td>
            </tr>
          ))}
        </Table>
        <p className="muted">
          Dữ liệu do CLI thu thập trước đây chỉ có số mới và tổng cộng; hai loại còn lại ghi “Không
          có dữ liệu”, không ghi 0.
        </p>

        <h2>Theo nhóm</h2>
        <Table
          label="Báo cáo theo nhóm"
          head={
            <>
              <th>Nhóm</th>
              {COUNTS}
            </>
          }
        >
          {SAMPLE_BY_GROUP.map((row) => (
            <tr key={row.name}>
              <td>{row.name}</td>
              <td>{row.fresh}</td>
              <td>{row.changed}</td>
              <td>{row.same}</td>
              <td>{row.total}</td>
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
              {COUNTS}
            </>
          }
        >
          {SAMPLE_BY_SESSION.map((row) => (
            <tr key={row.name}>
              <td>{row.name}</td>
              <td>{row.groups}</td>
              <td>{row.fresh}</td>
              <td>{row.changed}</td>
              <td>{row.same}</td>
              <td>{row.total}</td>
            </tr>
          ))}
        </Table>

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
          {[
            ["Số lượt chạy", "84", "79"],
            ["Đầy đủ / một phần / lỗi", "71% / 21% / 8%", "66% / 25% / 9%"],
            ["Số lượt lần đầu", "2", "1"],
            ["Thời gian trung bình", "6 phút", "7 phút"],
            ["Lượt trễ hơn 30 phút", "5", "9"],
            ["Lý do dừng nhiều nhất", "Đã đủ số bài tối đa", "Đã đủ số bài tối đa"],
          ].map(([name, now, before]) => (
            <tr key={name}>
              <td>{name}</td>
              <td>{now}</td>
              <td>{before}</td>
            </tr>
          ))}
        </Table>
      </Pending>
    </section>
  );
}
