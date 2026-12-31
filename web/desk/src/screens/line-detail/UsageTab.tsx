import { useInfiniteQuery } from "@tanstack/react-query";
import { EmptyState } from "../../components/EmptyState";
import { ErrorNote, SkeletonRows } from "../../components/TableStates";
import { Badge } from "../../components/ui";
import { formatCount, formatDayWAT, formatMB, formatTimeWAT } from "../../lib/format";
import { getUsage } from "./api";

// Usage records are 5-minute intervals read from the user plane (ogstun) by RatelMeter, newest first. The API pages them
// with a cursor, so older ones are loaded on request.
export function UsageTab({ lineKey }: { lineKey: string }) {
  const { data, isPending, isError, refetch, hasNextPage, fetchNextPage, isFetchingNextPage } = useInfiniteQuery({
    queryKey: ["line", lineKey, "usage"],
    queryFn: ({ pageParam }) => getUsage(lineKey, pageParam),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.nextCursor,
  });
  const items = data?.pages.flatMap((p) => p.items) ?? [];
  return (
    <section className="card card--table" aria-busy={isPending}>
      <h2 className="ld-h">Usage, in 5-minute intervals</h2>
      {isError ? <ErrorNote onRetry={() => void refetch()}>The usage could not be loaded.</ErrorNote> : (
        <div className="table-scroll"><table className="data-table">
          <thead><tr><th scope="col">Interval (WAT)</th><th scope="col" className="right">Uploaded (MB)</th><th scope="col" className="right">Downloaded (MB)</th><th scope="col">Charged to the allowance</th></tr></thead>
          <tbody>
            {isPending && <SkeletonRows columns={4} rows={4} />}
            {items.map((r) => (
              <tr key={r.periodStart}>
                <td className="num">{formatDayWAT(r.periodStart)}, {formatTimeWAT(r.periodStart)} to {formatTimeWAT(r.periodEnd)}</td>
                <td className="num right">{formatMB(r.bytesUp)}</td><td className="num right">{formatMB(r.bytesDown)}</td>
                <td>{r.rated ? <Badge tone="green">Rated</Badge> : <Badge tone="amber">Not yet</Badge>}</td>
              </tr>
            ))}
            {data && items.length === 0 && <tr><td colSpan={4}><EmptyState title="No usage in the last 24 hours.">Data this line uses shows here within about 5 minutes.</EmptyState></td></tr>}
          </tbody>
        </table></div>
      )}
      <div className="pager">
        <span className="muted num">{formatCount(items.length)} {items.length === 1 ? "interval" : "intervals"} shown, from the last 24 hours</span>
        {hasNextPage && <button type="button" className="btn btn--outline btn--sm" onClick={() => void fetchNextPage()} disabled={isFetchingNextPage}>{isFetchingNextPage ? "Loading..." : "Show older"}</button>}
      </div>
    </section>
  );
}
