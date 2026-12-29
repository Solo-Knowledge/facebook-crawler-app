import { Pending } from "../../pending/Pending";

export function Connections() {
  return (
    <div className="panel">
      <h2>Kết nối</h2>
      <Pending feature="connections">
        <p className="muted">Database: chưa kết nối. MinIO: chưa kết nối.</p>
        <div className="grid">
          <label className="pfield">
            Địa chỉ database
            <input type="text" />
          </label>
          <label className="pfield">
            Mật khẩu database
            <input type="password" />
          </label>
          <label className="pfield">
            Địa chỉ MinIO
            <input type="text" />
          </label>
          <label className="pfield">
            Khóa truy cập MinIO
            <input type="password" />
          </label>
        </div>
        <div className="actions left">
          <button type="button">Kiểm tra kết nối</button>
          <button type="button">Nhập từ file .env của CLI</button>
        </div>
      </Pending>
    </div>
  );
}
