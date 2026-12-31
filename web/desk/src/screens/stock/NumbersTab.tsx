import { useCallback, useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Drawer } from "../../components/Drawer";
import { EmptyState } from "../../components/EmptyState";
import { Pagination } from "../../components/Pagination";
import { SearchBox } from "../../components/SearchBox";
import { ErrorNote, SkeletonRows } from "../../components/TableStates";
import { Tabs } from "../../components/Tabs";
import { Badge, type Tone } from "../../components/ui";
import { formatMsisdn, formatWATShort } from "../../lib/format";
import { useCan } from "../../lib/permissions";
import { AddNumbersPanel } from "./AddNumbersPanel";
import { getNumbers } from "./api";
import type { NumberState, NumberTab } from "./types";

const PAGE_SIZE = 10;
const TABS: { key: NumberTab; label: string }[] = [{ key: "all", label: "All" }, { key: "available", label: "Available" }, { key: "in_use", label: "In use" }, { key: "quarantined", label: "Quarantined" }];
const TONE: Record<NumberState, Tone> = { available: "green", in_use: "blue", quarantined: "amber" };
const LABEL: Record<NumberState, string> = { available: "Available", in_use: "In use", quarantined: "Quarantined" };

// Every number in stock, searched on the server. Adding numbers (admins only, ADR 0014) opens beside the list, so the
// list stays in view and shows the new numbers as soon as they are in.
export function NumbersTab() {
  const [q, setQ] = useState("");
  const [tab, setTab] = useState<NumberTab>("all");
  const [page, setPage] = useState(1);
  const [adding, setAdding] = useState(false);
  const { data, isPending, isError, refetch } = useQuery({ queryKey: ["stock", "numbers", { q, tab, page }], queryFn: () => getNumbers({ q, tab, page, pageSize: PAGE_SIZE }), placeholderData: keepPreviousData });
  const manage = useCan()("manage_stock");
  const search = useCallback((term: string) => { setQ(term); setPage(1); }, []);
  return (
    <div className="page">
      <div className="stock-bar">
        <SearchBox label="Search numbers" placeholder="Digits of a phone number" value={q} onSearch={search} />
        {manage && <button type="button" className="btn" onClick={() => setAdding(true)}>Add numbers</button>}
      </div>
      <Tabs label="Numbers by state" items={TABS.map((t) => ({ ...t, count: data?.counts[t.key] }))} value={tab} onChange={(key) => { setTab(key); setPage(1); }} />
      <section className="card card--table" aria-busy={isPending}>
        {isError ? <ErrorNote onRetry={() => void refetch()}>The numbers could not be loaded.</ErrorNote> : (
          <div className="table-scroll"><table className="data-table">
            <thead><tr><th scope="col">Number</th><th scope="col">State</th><th scope="col">Available again from (WAT)</th></tr></thead>
            <tbody>
              {isPending && <SkeletonRows columns={3} />}
              {data?.items.map((n) => (
                <tr key={n.msisdn}><td className="num">{formatMsisdn(n.msisdn)}</td><td><Badge tone={TONE[n.state]}>{LABEL[n.state]}</Badge></td><td className="num">{n.availableFromEpoch ? formatWATShort(n.availableFromEpoch) : <span className="muted">Not waiting</span>}</td></tr>
              ))}
              {data && data.items.length === 0 && (
                <tr><td colSpan={3}>
                  <EmptyState title={q ? `No numbers match "${q}".` : "No numbers here yet."}>
                    {q ? <button type="button" className="btn btn--outline btn--sm" onClick={() => search("")}>Clear the search</button> : manage ? "Use Add numbers to put Ratelplus's numbers into stock." : "An admin adds numbers to stock."}
                  </EmptyState>
                </td></tr>
              )}
            </tbody>
          </table></div>
        )}
        {data && <Pagination page={page} pageSize={PAGE_SIZE} total={data.total} noun="numbers" onPage={setPage} />}
        <p className="muted stock-foot">A quarantined number rests for the period compliance sets before it can be given out again.</p>
      </section>
      {adding && <Drawer label="Add numbers" title="Add numbers" onClose={() => setAdding(false)}><AddNumbersPanel /></Drawer>}
    </div>
  );
}
