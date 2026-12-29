import { Pending } from "../../pending/Pending";

export function WorkerLimits() {
  return (
    <div className="panel">
      <h2>Giới hạn chạy ngầm</h2>
      <Pending feature="worker-limits">
        <div className="grid">
          <label className="pfield">
            Số trình duyệt chạy cùng lúc
            <input type="number" defaultValue={2} />
          </label>
          <label className="pfield">
            Số lượt mỗi giờ mỗi session
            <input type="number" defaultValue={10} />
          </label>
          <label className="pfield">
            Giữ nhật ký (ngày)
            <input type="number" defaultValue={90} />
          </label>
        </div>
        <div className="actions left">
          <button type="button" className="primary">
            Lưu giới hạn
          </button>
        </div>
      </Pending>
    </div>
  );
}
