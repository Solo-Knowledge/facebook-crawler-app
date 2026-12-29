import { Dialog } from "../../components/Dialog";
import { Pending } from "../../pending/Pending";

export function ProfilesDialog({ onClose }: { onClose: () => void }) {
  return (
    <Dialog title="Bộ cấu hình" onClose={onClose}>
      <Pending feature="crawl-profiles">
        <p className="muted">
          Một bộ cấu hình dùng chung cho nhiều nhóm; sửa bộ thì mọi nhóm đang dùng nó đổi theo.
        </p>
        <label className="pfield">
          Bộ đang dùng
          <select defaultValue="default">
            <option value="default">Mặc định (mọi nhóm)</option>
            <option value="own">Tự đặt riêng</option>
          </select>
        </label>
        <label className="pfield">
          Tên bộ mới
          <input type="text" />
        </label>
        <div className="actions">
          <button type="button">Tạo bộ mới</button>
          <button type="button" className="primary">
            Lưu
          </button>
        </div>
      </Pending>
    </Dialog>
  );
}
