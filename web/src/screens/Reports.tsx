import { useEffect, useState } from "react";
import {
  useInvalidate,
  useQueue,
  useReport,
  useReportOptions,
  type ReportQuery,
} from "../api/queries";
import { shiftDay, vietnamDay } from "../format";
import { Figures } from "./reports/Figures";
import { Filters } from "./reports/Filters";
import { PostTables } from "./reports/PostTables";

function lastSevenDays(): ReportQuery {
  const today = vietnamDay();
  return { start: shiftDay(today, -6), end: today, groupId: "", sessionId: "" };
}

export function Reports() {
  const [query, setQuery] = useState(lastSevenDays);
  const options = useReportOptions();
  const report = useReport(query);
  const queue = useQueue();
  const invalidate = useInvalidate();

  // A crawl that starts, ends or moves on changes the figures: ask again.
  const state = `${queue.data?.running.map((r) => r.run_id ?? r.target_id).join(",") ?? ""}/${queue.data?.waiting.length ?? 0}`;
  useEffect(() => {
    if (queue.data) void invalidate("report", "report-options");
  }, [state]);

  const data = report.data;
  const empty =
    data !== undefined &&
    data.figures.runs === 0 &&
    data.groups.length === 0 &&
    data.days.every((d) => d.counts.new + d.counts.changed + d.counts.unchanged === 0);

  return (
    <section>
      <div className="page-head">
        <h1>Báo cáo</h1>
      </div>
      <Filters query={query} options={options.data} onChange={setQuery} />
      <p className="muted">
        Mỗi bài tính một lần mỗi ngày, theo thứ tự mới, có thay đổi, không đổi. Số của nhiều ngày là
        tổng các ngày. Một bài có thể được nhiều session gặp, nên tổng các session có thể lớn hơn
        tổng chung.
      </p>
      {report.error && (
        <div role="alert" className="notice notice-bad">
          {report.error.message}
        </div>
      )}
      {empty && <p className="muted">Chưa có dữ liệu trong khoảng này</p>}
      {data && !empty && (
        <>
          <PostTables report={data} />
          <Figures report={data} />
        </>
      )}
    </section>
  );
}
