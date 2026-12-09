import { createContext, useContext } from "react";

// toast("Line 0700 000 0100 suspended") says an action worked; toast(message, "error") stays until dismissed.
// Without a <ToastProvider> (a screen rendered alone in a test) it does nothing.
export type ToastKind = "done" | "error";
export type ShowToast = (message: string, kind?: ToastKind) => void;

export const ToastContext = createContext<ShowToast>(() => undefined);
export const useToast = (): ShowToast => useContext(ToastContext);
