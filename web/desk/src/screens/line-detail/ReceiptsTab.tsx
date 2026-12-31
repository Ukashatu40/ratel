import { useEffect, useState } from "react";
import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { EmptyState } from "../../components/EmptyState";
import { ErrorNote } from "../../components/TableStates";
import { Tabs } from "../../components/Tabs";
import { formatGB, formatNaira, formatWAT } from "../../lib/format";
import { getWallet } from "../sell-sim/api";
import { getReceipts } from "./api";
import type { Receipt, ReceiptFilters } from "./realApi";
import "./ReceiptsTab.css";

const categories = [
  { key: "all", label: "All" },
  { key: "top_up", label: "Recharges" },
  { key: "purchase", label: "Plans & bundles" },
  { key: "renewal", label: "Auto-renewals" },
  { key: "welcome", label: "Bonuses" },
] as const;

function title(r: Receipt) {
  if (r.kind === "welcome") return "SIM welcome package";
  if (r.kind === "top_up") return "Airtime recharge";
  return r.offer_name || "Plan or bundle";
}

function ReceiptRow({ receipt: r }: { receipt: Receipt }) {
  const credit = r.amount_kobo > 0;
  const change = (credit ? "+" : "−") + formatNaira(Math.abs(r.amount_kobo));
  return (
    <details className="rc-row">
      <summary className="rc-grid">
        <span className="rc-date num">{formatWAT(r.created_at)}</span>
        <span className="rc-item"><b>{title(r)}</b><small>{r.channel}</small></span>
        <b className={`rc-amount num${credit ? " rc-credit" : ""}`}>{change}</b>
        <span className="rc-after num"><span>After </span>{formatNaira(r.balance_after_kobo)}</span>
      </summary>
      <div className="rc-details">
        <dl className="rc-math num">
          <div><dt>Airtime before</dt><dd>{formatNaira(r.balance_before_kobo)}</dd></div>
          <div><dt>{r.kind === "purchase" ? "Total charged" : r.kind === "welcome" ? "Bonus airtime" : "Amount credited"}
            {r.vat_kobo > 0 && <small>Includes {formatNaira(r.vat_kobo)} VAT</small>}</dt><dd>{change}</dd></div>
          <div><dt>Airtime after</dt><dd>{formatNaira(r.balance_after_kobo)}</dd></div>
        </dl>
        <dl className="rc-info">
          <div><dt>Reference</dt><dd>{r.reference}</dd></div>
          <div><dt>Status</dt><dd>{r.status}</dd></div>
          {r.data_bytes !== null && <div><dt>Data included</dt><dd>{formatGB(r.data_bytes)}</dd></div>}
          {r.source_kind && r.kind === "purchase" && <div><dt>Product</dt><dd>{r.source_kind === "plan" ? "Plan" : "Bundle"}</dd></div>}
          {r.valid_from !== null && <div><dt>Starts</dt><dd>{formatWAT(r.valid_from)}</dd></div>}
          {r.valid_to !== null && <div><dt>Data expiry</dt><dd>{formatWAT(r.valid_to)}</dd></div>}
          {r.kind !== "top_up" && r.data_bytes === null && <div className="rc-legacy"><dt>Data details</dt><dd>No linked allowance for this entry.</dd></div>}
        </dl>
      </div>
    </details>
  );
}

export function ReceiptsTab({ lineKey, lineId }: { lineKey: string; lineId: number }) {
  const [kind, setKind] = useState<ReceiptFilters["kind"]>("all");
  const [search, setSearch] = useState("");
  const [q, setQ] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  useEffect(() => {
    const timer = window.setTimeout(() => setQ(search.trim()), 300);
    return () => window.clearTimeout(timer);
  }, [search]);
  const filters = { kind, q, from, to };
  const invalid = !!from && !!to && from > to;
  const wallet = useQuery({ queryKey: ["wallet", lineId], queryFn: () => getWallet(lineId), staleTime: 0 });
  const history = useInfiniteQuery({
    queryKey: ["line", lineKey, "receipts", filters],
    queryFn: ({ pageParam }) => getReceipts(lineKey, filters, pageParam),
    initialPageParam: null as number | null,
    getNextPageParam: (last) => last.next_before,
    enabled: !invalid,
    staleTime: 0,
  });
  const rows = history.data?.pages.flatMap((page) => page.records) ?? [];
  const filtered = kind !== "all" || !!q || !!from || !!to;
  function reset() { setKind("all"); setFrom(""); setTo(""); setSearch(""); setQ(""); }
  return (
    <section className="card rc" aria-label="Recharges and bundles">
      <div className="rc-head">
        <div><h2>Recharges &amp; bundles</h2><p className="muted">Select a transaction to view its receipt. All times are WAT.</p></div>
        <div className="rc-balance">Airtime balance<b className="num">{wallet.isError ? "Unavailable" : wallet.data ? formatNaira(wallet.data.balanceKobo) : "…"}</b></div>
      </div>
      <div className="rc-tools">
        <label>Search<input className="input" type="search" maxLength={80} placeholder="Offer, channel or reference" value={search} onChange={(e) => setSearch(e.target.value)} /></label>
        <label>From<input className="input" type="date" min="1970-01-02" max={to || "9999-12-30"} value={from} onChange={(e) => setFrom(e.target.value)} /></label>
        <label>To<input className="input" type="date" min={from || "1970-01-02"} max="9999-12-30" value={to} onChange={(e) => setTo(e.target.value)} /></label>
        <button type="button" className="btn btn--outline" onClick={reset}>Reset</button>
      </div>
      <Tabs label="Transaction type" items={categories} value={kind} onChange={setKind} />
      {invalid ? <p role="alert">Choose an end date on or after the start date.</p> :
        history.isPending ? <div className="skeleton" style={{ height: 120 }} aria-busy="true" /> :
        history.isError && !history.isFetchNextPageError ? <ErrorNote onRetry={() => void history.refetch()}>Receipts could not be loaded.</ErrorNote> :
        rows.length === 0 ? <EmptyState title={filtered ? "No matching transactions." : "No recharges or bundles yet."}>{filtered && <button className="btn btn--quiet" type="button" onClick={reset}>Clear filters</button>}</EmptyState> :
        <>
          <div className="rc-grid rc-labels" aria-hidden="true"><span>Date and time</span><span>Activity</span><span className="rc-amount">Airtime change</span><span className="rc-after">Balance after</span></div>
          {rows.map((r) => <ReceiptRow key={r.reference} receipt={r} />)}
          <div className="rc-footer">
            <span aria-live="polite">{rows.length} {rows.length === 1 ? "transaction" : "transactions"} shown</span>
            {history.hasNextPage && <button type="button" className="btn btn--outline btn--sm" disabled={history.isFetchingNextPage} onClick={() => void history.fetchNextPage()}>{history.isFetchingNextPage ? "Loading…" : history.isFetchNextPageError ? "Retry older receipts" : "Show older"}</button>}
          </div>
        </>}
    </section>
  );
}
