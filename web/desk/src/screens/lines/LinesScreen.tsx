import { useCallback, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { EmptyState } from "../../components/EmptyState";
import { PageHeader } from "../../components/PageHeader";
import { Pagination } from "../../components/Pagination";
import { SearchBox } from "../../components/SearchBox";
import { ErrorNote, SkeletonRows } from "../../components/TableStates";
import { Tabs } from "../../components/Tabs";
import { DataStatus, SimStatus } from "../../components/LineStatus";
import { formatCount, formatMsisdn, formatWATShort } from "../../lib/format";
import { useCan } from "../../lib/permissions";
import { getLines } from "./api";
import { RowMenu } from "./RowMenu";
import { CareDialog } from "./CareDialog";
import type { CareKind, LineRow, LineTab } from "./types";

const PAGE_SIZE = 25;
const TABS: { key: LineTab; label: string }[] = [
  { key: "all", label: "All" }, { key: "awaiting_activation", label: "Awaiting activation" }, { key: "active", label: "Active" }, { key: "out_of_data", label: "Out of data" },
  { key: "suspended", label: "Suspended" }, { key: "expired", label: "Plan expired" }, { key: "terminated", label: "Terminated" },
];
const isTab = (v: string | null): v is LineTab => TABS.some((t) => t.key === v);

export default function LinesScreen() {
  // The search, state tab and page live in the URL, so a filtered view can be bookmarked and Back works.
  const [params, setParams] = useSearchParams();
  const can = useCan();
  const showsNames = can("read_customers"); // the API sends no names without it, and does not search them (ADR 0014)
  const columns = showsNames ? 7 : 6;
  const q = params.get("q") ?? "";
  const tab: LineTab = isTab(params.get("state")) ? (params.get("state") as LineTab) : "all";
  const page = Math.max(1, Number(params.get("page")) || 1);
  const [acting, setActing] = useState<{ kind: CareKind; line: LineRow } | null>(null);

  const { data, isPending, isError, refetch } = useQuery({
    queryKey: ["lines", { q, tab, page }],
    queryFn: () => getLines({ q, tab, page, pageSize: PAGE_SIZE }),
    placeholderData: keepPreviousData, // keep the old rows on screen while the new ones load
  });

  const go = (next: { q?: string; tab?: LineTab; page?: number }) => {
    const nq = next.q ?? q, nt = next.tab ?? tab, np = next.page ?? 1; // changing the search or tab goes back to page 1
    const p = new URLSearchParams();
    if (nq) p.set("q", nq);
    if (nt !== "all") p.set("state", nt);
    if (np > 1) p.set("page", String(np));
    setParams(p, { replace: true });
  };
  const search = useCallback((term: string) => {
    setParams((old) => { const p = new URLSearchParams(old); if (term) p.set("q", term); else p.delete("q"); p.delete("page"); return p; }, { replace: true });
  }, [setParams]);

  const total = data?.total ?? 0;

  return (
    <div className="page">
      <PageHeader title="Lines" context="Every SIM sold, with its plan and state.">
        {can("create_line") && <Link to="/sales/activate" className="btn">Sell SIM</Link>}
      </PageHeader>

      <Tabs label="Lines by state" items={TABS.map((t) => ({ ...t, count: data?.counts[t.key] }))} value={tab} onChange={(key) => go({ tab: key })} />
      <SearchBox label="Search lines" placeholder={showsNames ? "Name, phone number, ICCID or IMSI" : "Phone number, ICCID or IMSI"} value={q} onSearch={search} autoFocus
        note={q && data ? `${formatCount(data.counts.all)} ${data.counts.all === 1 ? "match" : "matches"}` : undefined} />

      <section className="card card--table" aria-busy={isPending}>
        {isError ? <ErrorNote onRetry={() => void refetch()}>The lines could not be loaded.</ErrorNote> : (
          <div className="table-scroll"><table className="data-table">
            <thead>
              <tr><th scope="col">Number</th>{showsNames && <th scope="col">Customer</th>}<th scope="col">Plan</th><th scope="col">SIM status</th><th scope="col">Data plan</th><th scope="col">Plan ends (WAT)</th><th scope="col"><span className="sr-only">Actions</span></th></tr>
            </thead>
            <tbody>
              {isPending && <SkeletonRows columns={columns} rows={8} />}
              {data?.items.map((l) => (
                <tr key={l.lineId}>
                  <td className="num"><Link className="link" to={`/lines/${l.lineId}`}>{formatMsisdn(l.msisdn)}</Link></td>
                  {showsNames && <td>{l.customerName}</td>}
                  <td>{l.planName}</td>
                  <td><SimStatus state={l.state} /></td>
                  <td><DataStatus state={l.state} pending={l.pendingWelcomeBytes} /></td>
                  <td className="num">{l.planEndsEpoch ? formatWATShort(l.planEndsEpoch) : <span className="muted">{l.pendingWelcomeBytes ? "7 days from connection" : l.state === "awaiting_activation" ? "Not started" : "—"}</span>}</td>
                  <td className="right"><RowMenu line={l} onAct={(kind, line) => setActing({ kind, line })} /></td>
                </tr>
              ))}
              {data && data.items.length === 0 && (
                <tr><td colSpan={columns}>
                  <EmptyState title={q ? `No lines match "${q}".` : "No lines here yet."}>
                    {q ? <button type="button" className="btn btn--outline btn--sm" onClick={() => search("")}>Clear the search</button> : tab !== "all" ? "No line is in this state." : can("create_line") ? "Sell a SIM to create the first line." : null}
                  </EmptyState>
                </td></tr>
              )}
            </tbody>
          </table></div>
        )}
        {data && <Pagination page={page} pageSize={PAGE_SIZE} total={total} noun="lines" onPage={(n) => go({ page: n })} />}
      </section>

      {acting && <CareDialog key={`${acting.kind}-${acting.line.lineId}`} kind={acting.kind} line={acting.line} onClose={() => setActing(null)} />}
    </div>
  );
}
