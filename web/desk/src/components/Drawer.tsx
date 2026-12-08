import { useEffect, useRef, type ReactNode } from "react";

// A panel from the right, to look at or edit one record of a list while the list stays in view. Focus moves into it when
// it opens and goes back to what opened it when it closes. Escape closes it, unless a dialog is open over it (then
// Escape belongs to the dialog).
export function Drawer({ title, label, onClose, children }: { title: ReactNode; label: string; onClose: () => void; children: ReactNode }) {
  const panel = useRef<HTMLElement>(null);
  const close = useRef(onClose);
  useEffect(() => { close.current = onClose; });

  useEffect(() => {
    const opener = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    panel.current?.focus();
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape" && !document.querySelector("dialog[open]")) close.current(); };
    document.addEventListener("keydown", esc);
    return () => {
      document.removeEventListener("keydown", esc);
      if (opener?.isConnected) opener.focus();
    };
  }, []);

  return (
    <aside className="drawer" ref={panel} tabIndex={-1} aria-label={label}>
      <div className="drawer__head">
        <h2>{title}</h2>
        <button type="button" className="drawer__close" onClick={onClose} aria-label="Close">✕</button>
      </div>
      {children}
    </aside>
  );
}
