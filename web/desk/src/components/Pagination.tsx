import { formatCount } from "../lib/format";

// "1 to 25 of 137 lines", Previous, Next: the same under every list.
export function Pagination({ page, pageSize, total, noun, onPage }: { page: number; pageSize: number; total: number; noun: string; onPage: (page: number) => void }) {
  const last = Math.max(1, Math.ceil(total / pageSize));
  const from = total === 0 ? 0 : (page - 1) * pageSize + 1;
  const to = Math.min(page * pageSize, total);
  return (
    <nav className="pager" aria-label={`Pages of ${noun}`}>
      <span className="muted num">{total === 0 ? `No ${noun}` : `${formatCount(from)} to ${formatCount(to)} of ${formatCount(total)} ${noun}`}</span>
      <div className="pager__buttons">
        <button type="button" className="btn btn--outline btn--sm" disabled={page <= 1} onClick={() => onPage(page - 1)}>Previous</button>
        <button type="button" className="btn btn--outline btn--sm" disabled={page >= last} onClick={() => onPage(page + 1)}>Next</button>
      </div>
    </nav>
  );
}
