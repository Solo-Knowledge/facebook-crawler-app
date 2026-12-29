import { Dialog } from "../../components/Dialog";
import { Pending } from "../../pending/Pending";

const STEPS = [
  "Kết nối database",
  "Kết nối MinIO",
  "Cập nhật cấu trúc database (có xác nhận đã sao lưu)",
  "Chọn đường dẫn trình duyệt",
  "Cài tác vụ Windows",
  "Thêm session đầu tiên",
];

export function SetupWizard({ onClose }: { onClose: () => void }) {
  return (
    <Dialog title="Thiết lập lần đầu" onClose={onClose} wide>
      <Pending feature="setup-wizard">
        <p className="muted">Mỗi bước có một lần kiểm tra thật trước khi sang bước sau.</p>
        <ol className="steps">
          {STEPS.map((step) => (
            <li key={step}>
              <span>{step}</span>
              <button type="button">Kiểm tra</button>
            </li>
          ))}
        </ol>
      </Pending>
    </Dialog>
  );
}
