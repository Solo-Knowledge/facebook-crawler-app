import { Pending } from "../../pending/Pending";

export function WindowsTask() {
  return (
    <div className="panel">
      <h2>Tác vụ Windows</h2>
      <Pending feature="windows-task">
        <p className="muted">
          Tình trạng: chưa cài. Task Scheduler sẽ đánh thức việc chạy ngầm mỗi 5 phút, kể cả khi
          không ai đăng nhập; mật khẩu Windows được giao cho Windows giữ, app không lưu.
        </p>
        <label className="pfield">
          Mật khẩu Windows
          <input type="password" />
        </label>
        <div className="actions left">
          <button type="button" className="primary">
            Cài tác vụ
          </button>
          <button type="button">Gỡ tác vụ</button>
        </div>
      </Pending>
    </div>
  );
}
