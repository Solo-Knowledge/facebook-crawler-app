import { BarChart } from "../components/BarChart";
import { Pending } from "../pending/Pending";
import {
  SAMPLE_ATTENTION,
  SAMPLE_DAYS,
  SAMPLE_GROUPS,
  SAMPLE_SESSIONS,
} from "../pending/samples";

const TODAY = SAMPLE_DAYS[SAMPLE_DAYS.length - 1]!;

/** What needs doing comes first, then what is running, then the numbers. */
export function Overview() {
  return (
    <section>
      <div className="page-head">
        <h1>Tổng quan</h1>
      </div>
      <Pending feature="overview" sample="page">
        <div className="panel">
          <h2>Cần xử lý</h2>
          <ul className="attention">
            {SAMPLE_ATTENTION.map((item) => (
              <li key={item.problem}>
                <div>
                  <strong>{item.problem}</strong>
                  <div className="muted">{item.impact}</div>
                </div>
                <button type="button">{item.action}</button>
              </li>
            ))}
          </ul>
        </div>
        <div className="panel">
          <h2>Đang chạy</h2>
          <p>
            {SAMPLE_GROUPS[0]} · {SAMPLE_SESSIONS[1]} · Đang đọc bài: 32/50 bài
          </p>
          <button type="button">Dừng nhóm đang chạy</button>
        </div>
        <div className="panel">
          <h2>Số liệu hôm nay</h2>
          <dl className="facts">
            <dt>Bài mới</dt>
            <dd>{TODAY.fresh}</dd>
            <dt>Bài cũ, có thay đổi</dt>
            <dd>{TODAY.changed}</dd>
            <dt>Bài cũ, không đổi</dt>
            <dd>{TODAY.same}</dd>
            <dt>Tổng cộng bài đang lưu</dt>
            <dd>{TODAY.total}</dd>
            <dt>Bình luận mới</dt>
            <dd>{TODAY.comments}</dd>
          </dl>
        </div>
        <div className="panel">
          <h2>Bài mới trong 7 ngày</h2>
          <BarChart
            label="Bài mới trong 7 ngày"
            bars={SAMPLE_DAYS.map((d) => ({ name: d.day, value: d.fresh }))}
          />
        </div>
      </Pending>
    </section>
  );
}
