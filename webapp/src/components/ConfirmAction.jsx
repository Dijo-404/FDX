import { useRef } from "react";
import * as AlertDialog from "@radix-ui/react-alert-dialog";
import "./Modal.css";

export default function ConfirmAction({
  open,
  onClose,
  title,
  description,
  confirmLabel,
  onConfirm,
  pending,
  error,
  danger = false,
}) {
  const opener = useRef(null);
  return (
    <AlertDialog.Root
      open={open}
      onOpenChange={(next) => !next && !pending && onClose()}
    >
      <AlertDialog.Portal>
        <AlertDialog.Overlay className="modal-backdrop">
          <AlertDialog.Content
            className="modal-card"
            onOpenAutoFocus={() => {
              opener.current = document.activeElement;
            }}
            onCloseAutoFocus={(event) => {
              event.preventDefault();
              opener.current?.focus();
            }}
            onEscapeKeyDown={(event) => pending && event.preventDefault()}
          >
            <header className="modal-head">
              <AlertDialog.Title asChild>
                <h2>{title}</h2>
              </AlertDialog.Title>
            </header>
            <div className="modal-body">
              <AlertDialog.Description asChild>
                <p>{description}</p>
              </AlertDialog.Description>
              {error ? (
                <p className="notice error" role="alert">
                  {error}
                </p>
              ) : null}
            </div>
            <footer className="modal-footer">
              <AlertDialog.Cancel asChild>
                <button type="button" className="btn" disabled={pending}>
                  Cancel
                </button>
              </AlertDialog.Cancel>
              <button
                type="button"
                className={`btn ${danger ? "danger" : "primary"}`}
                disabled={pending}
                onClick={onConfirm}
              >
                {pending ? "Please wait…" : confirmLabel}
              </button>
            </footer>
          </AlertDialog.Content>
        </AlertDialog.Overlay>
      </AlertDialog.Portal>
    </AlertDialog.Root>
  );
}
