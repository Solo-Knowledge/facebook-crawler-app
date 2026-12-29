import type { ReactNode } from "react";
import { Dialog } from "./Dialog";

/** Asks before a step that cannot be undone. */
export function Confirm({
  title,
  confirmLabel,
  busy = false,
  onConfirm,
  onCancel,
  children,
}: {
  title: string;
  confirmLabel: string;
  busy?: boolean;
  onConfirm: () => void;
  onCancel: () => void;
  children: ReactNode;
}) {
  return (
    <Dialog title={title} onClose={onCancel}>
      <div>{children}</div>
      <div className="actions">
        <button type="button" onClick={onCancel}>
          Hủy
        </button>
        <button type="button" className="danger" disabled={busy} onClick={onConfirm}>
          {confirmLabel}
        </button>
      </div>
    </Dialog>
  );
}
