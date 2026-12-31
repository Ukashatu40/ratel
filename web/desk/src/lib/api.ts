// Thin wrapper around fetch for the RatelBSS API. Errors use the contract shape {"error": {"code", "message"}}.
const BASE: string = import.meta.env.VITE_API_BASE_URL ?? "";

export class ApiError extends Error {
  status: number;
  code: string;
  constructor(status: number, code: string, message: string) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

// Called when a call other than sign-in answers 401: the session ended (30 minutes idle, 8 hours, or signed out elsewhere).
let onUnauthorized: (() => void) | null = null;
export function setUnauthorizedHandler(handler: (() => void) | null): void {
  onUnauthorized = handler;
}

async function request<T>(method: string, path: string, body?: unknown, idempotencyKey?: string): Promise<T> {
  const headers: Record<string, string> = { Accept: "application/json" };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (idempotencyKey) headers["Idempotency-Key"] = idempotencyKey; // every state-changing call accepts one
  if (method !== "GET") headers["X-Ratel-Desk"] = "1"; // the API refuses a changing request without it (a forged page cannot add it)
  const res = await fetch(BASE + path, {
    method,
    headers,
    credentials: "include", // the staff session cookie (POST /v1/auth/login sets it)
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (res.status === 401 && !path.startsWith("/v1/auth/")) onUnauthorized?.();
  if (!res.ok) {
    let code = "unknown";
    let message = res.statusText;
    try {
      const data = await res.json();
      code = data?.error?.code ?? code;
      message = data?.error?.message ?? message;
    } catch {
      /* response had no JSON body */
    }
    throw new ApiError(res.status, code, message);
  }
  if (res.status === 204) return undefined as T; // nothing to read
  return (await res.json()) as T;
}

export const apiGet = <T,>(path: string) => request<T>("GET", path);

// A file the API sends (a report). Errors are read as for any other call.
export async function apiGetFile(path: string): Promise<Blob> {
  const res = await fetch(BASE + path, { method: "GET", credentials: "include" });
  if (res.status === 401) onUnauthorized?.();
  if (!res.ok) {
    let code = "unknown";
    let message = res.statusText;
    try {
      const data = await res.json();
      code = data?.error?.code ?? code;
      message = data?.error?.message ?? message;
    } catch {
      /* response had no JSON body */
    }
    throw new ApiError(res.status, code, message);
  }
  return res.blob();
}
export const apiPost = <T,>(path: string, body: unknown, idempotencyKey?: string) => request<T>("POST", path, body, idempotencyKey);

// One key per user action. Reusing it on a retry makes the backend treat the retry as the same request.
export function newIdempotencyKey(): string {
  if (globalThis.crypto?.randomUUID) return globalThis.crypto.randomUUID();
  const b = new Uint8Array(16);
  globalThis.crypto.getRandomValues(b);
  return Array.from(b, (x) => x.toString(16).padStart(2, "0")).join("");
}
export const apiPut = <T,>(path: string, body: unknown, idempotencyKey?: string) => request<T>("PUT", path, body, idempotencyKey);

// A POST whose answer is a file (the printed voucher sheet). Errors come back as JSON, like every other call.
export async function apiPostFile(path: string, idempotencyKey?: string): Promise<Blob> {
  const headers: Record<string, string> = { Accept: "application/pdf, application/json", "X-Ratel-Desk": "1" };
  if (idempotencyKey) headers["Idempotency-Key"] = idempotencyKey;
  const res = await fetch(BASE + path, { method: "POST", headers, credentials: "include", cache: "no-store" });
  if (res.status === 401) onUnauthorized?.();
  if (!res.ok) {
    let code = "unknown";
    let message = res.statusText;
    try {
      const data = await res.json();
      code = data?.error?.code ?? code;
      message = data?.error?.message ?? message;
    } catch {
      /* response had no JSON body */
    }
    throw new ApiError(res.status, code, message);
  }
  return await res.blob();
}

// A POST with a JSON body whose answer is a file (the call records export). The headers come back too: the API says
// how many rows the file holds and its checksum there. Errors come back as JSON, like every other call.
export async function apiPostForFile(path: string, body: unknown, idempotencyKey?: string): Promise<{ blob: Blob; headers: Headers }> {
  const headers: Record<string, string> = { Accept: "text/csv, application/json", "Content-Type": "application/json", "X-Ratel-Desk": "1" };
  if (idempotencyKey) headers["Idempotency-Key"] = idempotencyKey;
  const res = await fetch(BASE + path, { method: "POST", headers, credentials: "include", cache: "no-store", body: JSON.stringify(body) });
  if (res.status === 401) onUnauthorized?.();
  if (!res.ok) {
    let code = "unknown";
    let message = res.statusText;
    try {
      const data = await res.json();
      code = data?.error?.code ?? code;
      message = data?.error?.message ?? message;
    } catch {
      /* response had no JSON body */
    }
    throw new ApiError(res.status, code, message);
  }
  return { blob: await res.blob(), headers: res.headers };
}

// One key per distinct request. While the request is the same (a retry after a lost reply) the key is reused, so the
// backend sees the same request; when anything in it changed, a new key starts a new request.
export interface KeySlot { signature: string | null; key: string | null }
export function keyFor(slot: KeySlot, signature: string): string {
  if (slot.signature !== signature || !slot.key) {
    slot.signature = signature;
    slot.key = newIdempotencyKey();
  }
  return slot.key;
}
