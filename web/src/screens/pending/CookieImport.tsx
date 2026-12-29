import { Dialog } from "../../components/Dialog";
import { Pending } from "../../pending/Pending";

export function CookieImport({ onClose }: { onClose: () => void }) {
  return (
    <Dialog title="Nhập cookie" onClose={onClose}>
      <Pending feature="cookie-import">
        <label className="inline">
          <input type="radio" name="source" defaultChecked /> Một file
        </label>
        <label className="inline">
          <input type="radio" name="source" /> Một thư mục
        </label>
        <label className="pfield">
          Đường dẫn
          <input type="text" />
        </label>
        <p className="muted">App không ghi cookie vào nhật ký hay báo cáo.</p>
        <div className="actions">
          <button type="button" className="primary">
            Nhập
          </button>
        </div>
      </Pending>
    </Dialog>
  );
}
