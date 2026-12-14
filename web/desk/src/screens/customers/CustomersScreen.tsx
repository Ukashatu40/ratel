import { useCallback, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { keepPreviousData, useMutation, useQuery } from "@tanstack/react-query";
import { EmptyState } from "../../components/EmptyState";
import { PageHeader } from "../../components/PageHeader";
import { Pagination } from "../../components/Pagination";
import { SearchBox } from "../../components/SearchBox";
import { ErrorNote, SkeletonRows } from "../../components/TableStates";
import { Tabs } from "../../components/Tabs";
import { Badge, KycBadge } from "../../components/ui";
import { formatCount } from "../../lib/format";
import { useCan } from "../../lib/permissions";
import { getCustomers, nccKycReport } from "./api";
import { CustomerDrawer } from "./CustomerDrawer";
import type { KycTab } from "./types";
import "./CustomersScreen.css";

const PAGE_SIZE = 10;
const COLUMNS = 5;
const TABS: { key: KycTab; label: string }[] = [
  { key: "all", label: "All" }, { key: "pending", label: "Pending" }, { key: "verified", label: "Verified" }, { key: "rejected", label: "Rejected" },
];
const isTab = (v: string | null): v is KycTab => TABS.some((t) => t.key === v);

// Last month in WAT, as YYYY-MM: the month NCC's report is usually due for.
const lastMonth = () => {
  const wat = new Date(Date.now() + 3600_000);
  const d = new Date(Date.UTC(wat.getUTCFullYear(), wat.getUTCMonth() - 1, 1));
  return d.toISOString().slice(0, 7);
};

// The NCC monthly KYC report (bss_ncc_kyc_report). Admins only: it holds NINs and NIMC records.
function NccKycReport() {
  const [month, setMonth] = useState(lastMonth);
  const download = useMutation({
    mutationFn: () => nccKycReport(month),
    onSuccess: (blob) => {
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `ratelplus-ncc-kyc-${month}.xlsx`;
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    },
  });
  return (
    <div className="cust-report">
      <label htmlFor="ncc-month" className="muted">NCC KYC report</label>
      <input id="ncc-month" className="input" type="month" value={month} onChange={(e) => setMonth(e.target.value)} />
      <button type="button" className="btn btn--outline" disabled={!/^\d{4}-\d{2}$/.test(month) || download.isPending} onClick={() => download.mutate()}>
        {download.isPending ? "Preparing..." : "Download"}
      </button>
      {download.isError && <span className="field__error" role="alert">Not downloaded: {download.error.message}</span>}
    </div>
  );
}

export default function CustomersScreen() {
  const canReport = useCan()("verify_kyc");
  // Search, KYC tab, page and the open customer all live in the URL: links can be shared and Back works.
  const [params, setParams] = useSearchParams();
  const q = params.get("q") ?? "";
  const tab: KycTab = isTab(params.get("kyc")) ? (params.get("kyc") as KycTab) : "all";
  const page = Math.max(1, Number(params.get("page")) || 1);
  const selected = params.get("customer");

  const { data, isPending, isError, refetch } = useQuery({
    queryKey: ["customers", { q, tab, page }],
    queryFn: () => getCustomers({ q, tab, page, pageSize: PAGE_SIZE }),
    placeholderData: keepPreviousData,
  });

  const go = (next: { q?: string; tab?: KycTab; page?: number }) => {
    const nq = next.q ?? q, nt = next.tab ?? tab, np = next.page ?? 1; // a new search or tab goes back to page 1
    const p = new URLSearchParams();
    if (nq) p.set("q", nq);
    if (nt !== "all") p.set("kyc", nt);
    if (np > 1) p.set("page", String(np));
    if (selected) p.set("customer", selected);
    setParams(p, { replace: true });
  };
  const search = useCallback((term: string) => {
    setParams((old) => { const p = new URLSearchParams(old); if (term) p.set("q", term); else p.delete("q"); p.delete("page"); return p; }, { replace: true });
  }, [setParams]);
  const open = (id: string | null) => {
    const p = new URLSearchParams(params);
    if (id) p.set("customer", id); else p.delete("customer");
    setParams(p, { replace: true });
  };

  const total = data?.total ?? 0;

  return (
    <div className={`page${selected ? " cust--open" : ""}`}>
      <PageHeader title="Customers" context="Subscribers and their identity checks.">{canReport && <NccKycReport />}</PageHeader>

      <Tabs label="Customers by identity check" items={TABS.map((t) => ({ ...t, count: data?.counts[t.key] }))} value={tab} onChange={(key) => go({ tab: key })} />
      <SearchBox label="Search customers" placeholder="Name, phone number or email" value={q} onSearch={search}
        note={q && data ? `${formatCount(data.counts.all)} ${data.counts.all === 1 ? "match" : "matches"}` : undefined} />

      <section className="card card--table" aria-busy={isPending}>
        {isError ? <ErrorNote onRetry={() => void refetch()}>The customers could not be loaded.</ErrorNote> : (
          <div className="table-scroll"><table className="data-table">
            <thead><tr><th scope="col">Name</th><th scope="col">Phone</th><th scope="col">Email</th><th scope="col" className="right">Lines</th><th scope="col">Identity check</th></tr></thead>
            <tbody>
              {isPending && <SkeletonRows columns={COLUMNS} />}
              {data?.items.map((c) => (
                <tr key={c.id} className={selected === c.id ? "cust-row--on" : undefined}>
                  <td><button type="button" className="link" aria-expanded={selected === c.id} onClick={() => open(c.id)}>{c.name}</button></td>
                  <td className="num">{c.phone}</td>
                  <td>{c.email || <span className="muted">None</span>}</td>
                  <td className="num right">{c.linesCount > 0 ? <Link className="link" to={`/lines?q=${encodeURIComponent(c.name)}`} aria-label={`${c.linesCount} ${c.linesCount === 1 ? "line" : "lines"} of ${c.name}`}>{c.linesCount} {c.linesCount === 1 ? "line" : "lines"}</Link> : <span className="muted">None</span>}</td>
                  <td><div className="cust-tags"><KycBadge status={c.kycStatus} />{c.blocked && <Badge tone="red">Blocked</Badge>}</div></td>
                </tr>
              ))}
              {data && data.items.length === 0 && (
                <tr><td colSpan={COLUMNS}>
                  <EmptyState title={q ? `No customers match "${q}".` : "No customers here yet."}>
                    {q ? <button type="button" className="btn btn--outline btn--sm" onClick={() => search("")}>Clear the search</button> : tab !== "all" ? "No customer has this identity check status." : "Customers are registered when a SIM is sold."}
                  </EmptyState>
                </td></tr>
              )}
            </tbody>
          </table></div>
        )}
        {data && <Pagination page={page} pageSize={PAGE_SIZE} total={total} noun="customers" onPage={(n) => go({ page: n })} />}
      </section>

      {selected && <CustomerDrawer key={selected} id={selected} onClose={() => open(null)} />}
    </div>
  );
}
