import type { ReactNode } from "react";

// While a table loads: grey bars in the shape of its rows, so the header stays put and nothing jumps.
export function SkeletonRows({ columns, rows = 6 }: { columns: number; rows?: number }) {
  return (
    <>
      <tr className="sr-only"><td colSpan={columns} role="status">Loading...</td></tr>
      {Array.from({ length: rows }, (_, r) => (
        <tr key={r} aria-hidden="true">
          {Array.from({ length: columns }, (_, c) => <td key={c}><span className="skeleton-bar" style={{ width: `${40 + ((r * 7 + c * 13) % 45)}%` }} /></td>)}
        </tr>
      ))}
    </>
  );
}

// One part of a page failed: say what, and offer to try again. The rest of the page stays.
export function ErrorNote({ children, onRetry }: { children: ReactNode; onRetry?: () => void }) {
  return (
    <div className="error-note" role="alert">
      <span>{children}</span>
      {onRetry && <button type="button" className="btn btn--outline btn--sm" onClick={onRetry}>Try again</button>}
    </div>
  );
}
