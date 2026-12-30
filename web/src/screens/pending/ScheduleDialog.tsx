import { Dialog } from "../../components/Dialog";
import { Pending } from "../../pending/Pending";

/** Stage 2 and 3 fields of section 7 of the design (schedule, hours, priority, media, backfill);
 * the per-run limits moved to the crawl profiles. Nothing here is saved yet. */
export function ScheduleDialog({ onClose }: { onClose: () => void }) {
  return (
    <Dialog title="Đặt lịch" onClose={onClose} wide>
      <Pending feature="schedule">
        <div className="grid">
          <label className="pfield">
            Quét bài mới, mỗi (giờ)
            <input type="number" defaultValue={2} />
          </label>
          <label className="pfield">
            Quét hoạt động gần đây, mỗi (giờ)
            <input type="number" defaultValue={6} />
          </label>
          <label className="pfield">
            Chạy từ giờ
            <input type="time" defaultValue="07:00" />
          </label>
          <label className="pfield">
            Đến giờ (được qua nửa đêm)
            <input type="time" defaultValue="23:00" />
          </label>
          <label className="pfield">
            Ngừng cập nhật bình luận sau (ngày không có hoạt động mới)
            <input type="number" defaultValue={30} />
          </label>
          <label className="pfield">
            Ưu tiên
            <select defaultValue="normal">
              <option value="high">Cao</option>
              <option value="normal">Bình thường</option>
              <option value="low">Thấp</option>
            </select>
          </label>
        </div>
        <label className="inline">
          <input type="checkbox" defaultChecked /> Tải ảnh và video
        </label>
        <h3>Lấy bài cũ</h3>
        <div className="grid">
          <label className="pfield">
            Số bài
            <input type="number" defaultValue={1000} />
          </label>
          <label className="pfield">
            Số lần cuộn
            <input type="number" defaultValue={1000} />
          </label>
          <label className="pfield">
            Thời gian tối đa (giờ)
            <input type="number" defaultValue={2} />
          </label>
        </div>
        <div className="actions">
          <button type="button" className="primary">
            Đặt lịch
          </button>
        </div>
      </Pending>
    </Dialog>
  );
}
