import type { ReportOptions, ReportQuery } from "../../api/queries";

export function Filters({
  query,
  options,
  onChange,
}: {
  query: ReportQuery;
  options: ReportOptions | undefined;
  onChange: (next: ReportQuery) => void;
}) {
  const set = (patch: Partial<ReportQuery>) => onChange({ ...query, ...patch });
  return (
    <div className="panel toolbar">
      <label className="pfield">
        Từ ngày
        <input
          type="date"
          value={query.start}
          max={query.end}
          onChange={(e) => e.target.value && set({ start: e.target.value })}
        />
      </label>
      <label className="pfield">
        Đến ngày
        <input
          type="date"
          value={query.end}
          min={query.start}
          onChange={(e) => e.target.value && set({ end: e.target.value })}
        />
      </label>
      <label className="pfield">
        Nhóm
        <select
          aria-label="Nhóm"
          value={query.groupId}
          onChange={(e) => set({ groupId: e.target.value })}
        >
          <option value="">Tất cả nhóm</option>
          {options?.groups.map((g) => (
            <option key={g.id} value={g.id}>
              {g.removed ? `${g.name} (đã xóa)` : g.name}
            </option>
          ))}
        </select>
      </label>
      <label className="pfield">
        Session
        <select
          aria-label="Session"
          value={query.sessionId}
          onChange={(e) => set({ sessionId: e.target.value })}
        >
          <option value="">Tất cả session</option>
          {options?.sessions.map((s) => (
            <option key={s.id} value={s.id}>
              {s.name}
            </option>
          ))}
        </select>
      </label>
    </div>
  );
}
