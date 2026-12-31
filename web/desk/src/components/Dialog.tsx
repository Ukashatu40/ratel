import { useEffect, useRef, type ReactNode } from "react";

// A native modal dialog: the browser keeps focus inside it, closes it on Escape and returns focus to what opened it.
// Put the buttons in <div className="dialog__actions">, the confirming one last and named after what it does.
export function Dialog({ title, wide, onClose, children, preventClose }: { preventClose?: boolean; title: string; wide?: boolean; onClose: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => { ref.current?.showModal(); }, []);
  return <dialog ref={ref} className={`dialog${wide ? " dialog--wide" : ""}`} onCancel={event => { if (preventClose) event.preventDefault(); }} onClose={onClose} aria-label={title}><h2>{title}</h2>{children}</dialog>;
}
