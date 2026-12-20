import { Link, useSearchParams } from "react-router";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { GroupedBarChart } from "../../components/charts/charts";
import { EmptyState } from "../../components/EmptyState";
import { KeyFigure } from "../../components/KeyFigure";
import { PageHeader } from "../../components/PageHeader";
import { Pagination } from "../../components/Pagination";
import { ErrorNote, SkeletonRows } from "../../components/TableStates";
import { Tabs } from "../../components/Tabs";
import { Badge, type Tone } from "../../components/ui";
import { formatCount, formatMsisdn, formatNaira, formatWATShort, weekdayShort } from "../../lib/format";
import { getLedger, getWalletSummary } from "./api";
import { LineFinder } from "./LineFinder";
import { LineWalletCard } from "./LineWalletCard";
import { KIND_LABEL, KNOWN_KINDS, type LedgerTab } from "./types";
import "./WalletScreen.css";

const PAGE_SIZE = 10;
const COLUMNS = 7;
const KIND_TONE: Record<string, Tone> = { welcome: "blue", top_up: "green", purchase: "blue", vat: "grey", correction: "amber", call: "blue" };
// The tabs are "All", the kinds we know, and any other kind the API reports.
const tabsFor = (counts: Record<string, number> | undefined): { key: LedgerTab; label: string }[] => {
  const extra = Object.keys(counts ?? {}).filter((k) => k !== "all" && !KNOWN_KINDS.includes(k));
  return [{ key: "all", label: "All" }, ...[...KNOWN_KINDS, ...extra].map((k) => ({ key: k, label: KIND_LABEL[k] ?? k }))];
};

// Money in naira, with its sign, for reading. The whole kobo beside it are what is stored, for an auditor.
const signed = (kobo: number, text: string) => `${kobo >= 0 ? "+" : "-"}${text}`;

export default function WalletScreen() {
  // The selected line, ledger filter and page live in the URL. The Top-Up button on a line links here with ?line=.
  const [params, setParams] = useSearchParams();
  const line = params.get("line");
  const kind: LedgerTab = params.get("kind") || "all";
  const page = Math.max(1, Number(params.get("page")) || 1);

  const summary = useQuery({ queryKey: ["wallet", "summary"], queryFn: getWalletSummary, refetchInterval: 60_000 });
  const ledger = useQuery({ queryKey: ["ledger", { line, kind, page }], queryFn: () => getLedger({ line, kind, page, pageSize: PAGE_SIZE }), placeholderData: keepPreviousData });

  const go = (next: { line?: string | null; kind?: LedgerTab; page?: number }) => {
    const nl = next.line === undefined ? line : next.line, nk = next.kind ?? kind, np = next.page ?? 1; // a new line or filter goes back to page 1
    const p = new URLSearchParams();
    if (nl) p.set("line", nl);
    if (nk !== "all") p.set("kind", nk);
    if (np > 1) p.set("page", String(np));
    setParams(p, { replace: true });
  };

  const s = summary.data;
  const total = ledger.data?.total ?? 0;
  const thousands = (kobo: number) => Math.round(kobo / 100 / 100) / 10; // naira in thousands, one decimal

  return (
    <div className="page">
      <PageHeader title="Airtime & ledger" context="Check a line’s airtime, recharges and usage. Welcome airtime is listed separately from paid top-ups." />

      {s ? (
        <div className="figures figures--three">
          <KeyFigure label="Total airtime balance" value={formatNaira(s.totalBalanceKobo)} context="Includes unspent welcome airtime" />
          <KeyFigure label="Lines with airtime" value={formatCount(s.walletsWithBalance)} context="Lines with a positive balance" />
          <KeyFigure label="Ledger entries today" value={formatCount(s.entriesToday)} context="Since 00:00 WAT" />
        </div>
      ) : summary.isError ? (
        <div className="card"><ErrorNote onRetry={() => void summary.refetch()}>The summary could not be loaded.</ErrorNote></div>
      ) : <div className="card skeleton" style={{ height: 88 }} aria-busy="true" />}

      <LineFinder onPick={(lineId) => go({ line: lineId })} />
      {line && <LineWalletCard key={line} lineKey={line} onClear={() => go({ line: null })} />}

      <Tabs label="Ledger entries by kind" items={tabsFor(ledger.data?.counts).map((t) => ({ ...t, count: ledger.data ? ledger.data.counts[t.key] ?? 0 : undefined }))} value={kind} onChange={(key) => go({ kind: key })} />

      <div className={line ? undefined : "wal-grid"}>
        <section className="card card--table" aria-busy={ledger.isPending}>
          {ledger.isError ? <ErrorNote onRetry={() => void ledger.refetch()}>The ledger could not be loaded.</ErrorNote> : (
            <div className="table-scroll"><table className="data-table">
              <thead><tr><th scope="col">Created (WAT)</th><th scope="col">Line</th><th scope="col">Kind</th><th scope="col" className="right">Amount</th><th scope="col" className="right">Kobo</th><th scope="col">Reference</th><th scope="col" className="right">Entry</th></tr></thead>
              <tbody>
                {ledger.isPending && <SkeletonRows columns={COLUMNS} />}
                {ledger.data?.items.map((e) => (
                  <tr key={e.entryId}>
                    <td className="num">{formatWATShort(e.createdAt)}</td>
                    <td className="num"><Link className="link" to={`/lines/${e.lineId}`}>{formatMsisdn(e.msisdn)}</Link></td>
                    <td><Badge tone={KIND_TONE[e.kind] ?? "grey"}>{KIND_LABEL[e.kind] ?? e.kind}</Badge></td>
                    <td className={`num right ${e.amountKobo >= 0 ? "wal-in" : "wal-out"}`}><b>{signed(e.amountKobo, formatNaira(Math.abs(e.amountKobo)))}</b></td>
                    <td className="num right muted">{signed(e.amountKobo, formatCount(Math.abs(e.amountKobo)))}</td>
                    <td className="wal-ref">{e.reference}</td>
                    <td className="num right muted">{e.entryId}</td>
                  </tr>
                ))}
                {ledger.data && ledger.data.items.length === 0 && (
                  <tr><td colSpan={COLUMNS}><EmptyState title="No entries here.">{line ? "This line has no ledger entry of this kind." : "Nothing of this kind has been recorded yet."}</EmptyState></td></tr>
                )}
              </tbody>
            </table></div>
          )}
          {ledger.data && <Pagination page={page} pageSize={PAGE_SIZE} total={total} noun="entries" onPage={(n) => go({ page: n })} />}
        </section>

        {!line && s && (
          <section className="card">
            <h2>Money in and out, last 7 days</h2>
            <p className="muted">Naira per day, in thousands</p>
            <GroupedBarChart label={`Money in and out per day: ${s.daily.map((d) => `${weekdayShort(d.date)} in ${formatNaira(d.inKobo)}, out ${formatNaira(d.outKobo)}`).join("; ")}`} a={s.daily.map((d) => thousands(d.inKobo))} b={s.daily.map((d) => thousands(d.outKobo))} labels={s.daily.map((d) => weekdayShort(d.date))} />
            <div className="wal-legend">
              <span><i style={{ background: "#00338d" }} />Money in</span>
              <span><i style={{ background: "#ffcc00" }} />Money out</span>
            </div>
          </section>
        )}
      </div>
    </div>
  );
}
