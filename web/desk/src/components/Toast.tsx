import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { ToastContext, type ToastKind } from "./toastContext";

interface Shown { id: number; message: string; kind: ToastKind }
const DONE_MS = 5000; // a result is read at a glance; an error stays until it is dismissed
const MOST = 3;

// Results of an action, bottom right. Read out by a screen reader without taking focus (status), errors at once (alert).
export function ToastProvider({ children }: { children: ReactNode }) {
  const [shown, setShown] = useState<Shown[]>([]);
  const next = useRef(1);
  const timers = useRef(new Map<number, ReturnType<typeof setTimeout>>());

  const dismiss = useCallback((id: number) => {
    clearTimeout(timers.current.get(id));
    timers.current.delete(id);
    setShown((all) => all.filter((t) => t.id !== id));
  }, []);

  const show = useCallback((message: string, kind: ToastKind = "done") => {
    const id = next.current++;
    setShown((all) => [...all, { id, message, kind }].slice(-MOST));
    if (kind === "done") timers.current.set(id, setTimeout(() => dismiss(id), DONE_MS));
  }, [dismiss]);

  useEffect(() => {
    const pending = timers.current;
    return () => pending.forEach((t) => clearTimeout(t));
  }, []);

  return (
    <ToastContext.Provider value={show}>
      {children}
      <div className="toasts">
        {shown.map((t) => (
          <div key={t.id} className={`toast${t.kind === "error" ? " toast--error" : ""}`} role={t.kind === "error" ? "alert" : "status"}>
            <span>{t.message}</span>
            <button type="button" className="toast__close" aria-label="Dismiss" onClick={() => dismiss(t.id)}>✕</button>
          </div>
        ))}
      </div>
    </ToastContext.Provider>
  );
}
