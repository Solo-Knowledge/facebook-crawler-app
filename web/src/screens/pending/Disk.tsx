import { Pending } from "../../pending/Pending";

export function Disk() {
  return (
    <div className="panel">
      <h2>Ổ đĩa</h2>
      <Pending feature="disk">
        <p className="muted">
          Dung lượng còn trống: chưa đọc. Khi ổ đĩa còn dưới 1 GB, app ngừng tải ảnh và video; việc
          đọc nội dung vẫn tiếp tục.
        </p>
        <div className="actions left">
          <button type="button">Đọc dung lượng</button>
        </div>
      </Pending>
    </div>
  );
}
