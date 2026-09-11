import { useRef } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import Icon from "./Icon";
import "./Modal.css";

export default function Modal({
  open,
  title,
  description,
  onClose,
  children,
  footer,
  busy = false,
}) {
  const opener = useRef(null);
  return (
    <Dialog.Root
      open={open}
      onOpenChange={(next) => !next && !busy && onClose()}
    >
      <Dialog.Portal>
        <Dialog.Overlay className="modal-backdrop">
          <Dialog.Content
            className="modal-card"
            onOpenAutoFocus={() => {
              opener.current = document.activeElement;
            }}
            onCloseAutoFocus={(event) => {
              event.preventDefault();
              opener.current?.focus();
            }}
            {...(!description ? { "aria-describedby": undefined } : {})}
            onEscapeKeyDown={(event) => busy && event.preventDefault()}
            onPointerDownOutside={(event) => busy && event.preventDefault()}
          >
            <header className="modal-head">
              <div>
                <Dialog.Title asChild>
                  <h2>{title}</h2>
                </Dialog.Title>
                {description ? (
                  <Dialog.Description asChild>
                    <p>{description}</p>
                  </Dialog.Description>
                ) : null}
              </div>
              <Dialog.Close asChild>
                <button
                  type="button"
                  className="icon-button"
                  disabled={busy}
                  aria-label="Close dialog"
                >
                  <Icon name="close" size={18} />
                </button>
              </Dialog.Close>
            </header>
            <div className="modal-body">
              <fieldset className="modal-fields" disabled={busy}>
                {children}
              </fieldset>
            </div>
            {footer ? <footer className="modal-footer">{footer}</footer> : null}
          </Dialog.Content>
        </Dialog.Overlay>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
