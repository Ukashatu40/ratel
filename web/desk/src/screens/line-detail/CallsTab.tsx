import { useInfiniteQuery } from "@tanstack/react-query";
import { EmptyState } from "../../components/EmptyState";
import { ErrorNote, SkeletonRows } from "../../components/TableStates";
import { Badge } from "../../components/ui";
import { formatCount, formatDuration, formatMsisdn, formatWATShort } from "../../lib/format";
import { getCalls } from "./api";
import type { EndReason } from "./types";

// How a call ended, in words for staff. The set is the agreement's proposal (types.ts); the tones follow what
// the caller or the customer would call a good outcome.
const RESULT: Record<EndReason, { label: string; tone: "green" | "grey" | "amber" | "red" }> = {
  completed: { label: "Answered", tone: "green" },
  cancelled: { label: "Caller hung up before it was answered", tone: "grey" },
  declined: { label: "Declined", tone: "grey" },
  not_answered: { label: "Not answered (busy or no reply)", tone: "amber" },
  unavailable: { label: "Could not be reached", tone: "amber" },
  failed: { label: "Failed", tone: "red" },
};

// Calls are free between Ratelplus lines for now, so there is no charge column.
export function CallsTab({ lineKey, msisdn }: { lineKey: string; msisdn: string }) {
  const { data, isPending, isError, refetch, hasNextPage, fetchNextPage, isFetchingNextPage } = useInfiniteQuery({
    queryKey: ["line", lineKey, "calls"],
    queryFn: ({ pageParam }) => getCalls(lineKey, msisdn, pageParam),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.nextCursor,
  });
  const items = data?.pages.flatMap((p) => p.items) ?? [];
  return (
    <section className="card card--table" aria-busy={isPending}>
      <h2 className="ld-h">Calls, last 30 days</h2>
      {isError ? <ErrorNote onRetry={() => void refetch()}>The calls could not be loaded.</ErrorNote> : (
        <div className="table-scroll"><table className="data-table">
          <thead><tr><th scope="col">Start (WAT)</th><th scope="col">Number</th><th scope="col" className="right">Rang for</th><th scope="col" className="right">Talk time</th><th scope="col">Result</th></tr></thead>
          <tbody>
            {isPending && <SkeletonRows columns={5} rows={4} />}
            {items.map((c) => {
              const result = RESULT[c.endReason] ?? { label: c.endReason, tone: "grey" as const };
              return (
                <tr key={c.callId}>
                  <td className="num">{formatWATShort(c.startedAt)}</td>
                  <td className="num"><span className="muted">{c.direction === "outgoing" ? "To" : "From"}</span> {formatMsisdn(c.number)}</td>
                  <td className="num right">{formatDuration((c.answeredAt ?? c.endedAt) - c.startedAt)}</td>
                  <td className="num right">{c.answeredAt ? formatDuration(c.endedAt - c.answeredAt) : <span className="muted">None</span>}</td>
                  <td><Badge tone={result.tone}>{result.label}</Badge></td>
                </tr>
              );
            })}
            {data && items.length === 0 && <tr><td colSpan={5}><EmptyState title="No calls in the last 30 days.">Calls this line makes or receives show here when they end.</EmptyState></td></tr>}
          </tbody>
        </table></div>
      )}
      <div className="pager">
        <span className="muted num">{formatCount(items.length)} {items.length === 1 ? "call" : "calls"} shown, from the last 30 days</span>
        {hasNextPage && <button type="button" className="btn btn--outline btn--sm" onClick={() => void fetchNextPage()} disabled={isFetchingNextPage}>{isFetchingNextPage ? "Loading..." : "Show older"}</button>}
      </div>
    </section>
  );
}
