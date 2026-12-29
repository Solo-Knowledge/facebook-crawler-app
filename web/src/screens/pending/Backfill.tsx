import { Dialog } from "../../components/Dialog";
import { Pending } from "../../pending/Pending";

/** Reading old posts of one group between two dates; the end date is not included. */
export function Backfill({ onClose }: { onClose: () => void }) {
  return (
    <Dialog title="Lấy bài cũ" onClose={onClose}>
      <Pending feature="backfill">
        <label className="pfield">
          Nhóm
          <select defaultValue="">
            <option value="">Chọn nhóm</option>
          </select>
        </label>
        <div className="grid">
          <label className="pfield">
            Từ ngày (tính cả ngày này)
            <input type="date" />
          </label>
          <label className="pfield">
            Đến ngày (không tính ngày này)
            <input type="date" />
          </label>
        </div>
        <p className="muted">
          Khoảng ngày là [từ, đến). Giới hạn mỗi lượt: 1.000 bài, 1.000 lần cuộn, 2 giờ.
        </p>
        <div className="actions">
          <button type="button" className="primary">
            Bắt đầu lấy bài cũ
          </button>
        </div>
      </Pending>
    </Dialog>
  );
}
