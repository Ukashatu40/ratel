import { useQuery } from "@tanstack/react-query";
import { EmptyState } from "../../components/EmptyState";
import { ErrorNote } from "../../components/TableStates";
import { formatWAT } from "../../lib/format";
import { getHistory } from "./api";

// The audit trail (ACC-3): append-only, newest first. Every change shows who made it and why.
export function HistoryTab({ lineKey }: { lineKey: string }) {
  const { data, isPending, isError, refetch } = useQuery({ queryKey: ["line", lineKey, "history"], queryFn: () => getHistory(lineKey) });
  return (
    <section className="card">
      <h2>History</h2>
      {isPending && <div className="skeleton" style={{ height: 96, marginTop: 8 }} aria-busy="true" />}
      {isError && <ErrorNote onRetry={() => void refetch()}>The history could not be loaded.</ErrorNote>}
      <ol className="timeline">
        {data?.map((e) => (
          <li key={`${e.at}-${e.to}-${e.reason}`}>
            <b>{e.from === e.to ? (e.reason.startsWith("Complimentary data") ? "Data grant" : "Line update") : e.from ? `${e.from} to ${e.to}` : e.to}</b> by {e.actor}
            <small>{formatWAT(e.at)}{e.reason ? `. ${e.reason}` : ""}</small>
          </li>
        ))}
      </ol>
      {data && data.length === 0 && <EmptyState title="No changes recorded yet.">Every change of state shows here with who made it and why.</EmptyState>}
    </section>
  );
}