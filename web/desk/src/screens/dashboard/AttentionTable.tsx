import { useState } from "react";
import { Link } from "react-router";
import { EmptyState } from "../../components/EmptyState";
import { Tabs } from "../../components/Tabs";
import { Badge, StateBadge } from "../../components/ui";
import { formatMsisdn, formatWATShort } from "../../lib/format";
import type { AttentionItem } from "./types";

type Filter = "all" | "out_of_data" | "pending_kyc";
const FILTERS: { key: Filter; label: string }[] = [
  { key: "all", label: "All" },
  { key: "out_of_data", label: "Out of data" },
  { key: "pending_kyc", label: "Pending KYC" },
];

// What an agent acts on first: lines that ran out of data and customers waiting for an identity check. Each row leads
// straight to where it is dealt with: the number to its line, "Review KYC" to the customer's identity check.
export function AttentionTable({ items }: { items: AttentionItem[] }) {
  const [filter, setFilter] = useState<Filter>("all");
  const rows = filter === "all" ? items : items.filter((i) => i.issue === filter);
  const count = (f: Filter) => (f === "all" ? items.length : items.filter((i) => i.issue === f).length);
  return (
    <section className="card card--table" aria-labelledby="attention-title">
      <div className="attention__head">
        <h2 id="attention-title">Lines needing attention</h2>
        <Tabs label="Kind of issue" items={FILTERS.map((f) => ({ ...f, count: count(f.key) }))} value={filter} onChange={setFilter} />
      </div>
      <div className="table-scroll"><table className="data-table">
        <thead>
          <tr><th scope="col">Number</th><th scope="col">Customer</th><th scope="col">Issue</th><th scope="col">Since (WAT)</th><th scope="col"><span className="sr-only">Action</span></th></tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={`${r.issue}-${r.customerId}-${r.lineId ?? 0}`}>
              <td className="num">
                {r.msisdn === null ? <span className="muted">No line yet</span> : r.lineId !== null ? <Link className="link" to={`/lines/${r.lineId}`}>{formatMsisdn(r.msisdn)}</Link> : formatMsisdn(r.msisdn)}
              </td>
              <td>{r.customerName}</td>
              <td>{r.issue === "pending_kyc" ? <Badge tone="amber">Pending KYC</Badge> : <StateBadge state="out_of_data" />}</td>
              <td className="num">{formatWATShort(r.sinceEpoch)}</td>
              <td className="right">
                {r.issue === "pending_kyc" && <Link className="btn btn--outline btn--sm" to={`/customers?customer=${r.customerId}`} aria-label={`Review KYC for ${r.customerName}`}>Review KYC</Link>}
              </td>
            </tr>
          ))}
          {rows.length === 0 && <tr><td colSpan={5}><EmptyState title="Nothing needs attention here.">{filter === "all" ? "No line is out of data and no customer is waiting for an identity check." : "Choose All to see the other kind."}</EmptyState></td></tr>}
        </tbody>
      </table></div>
    </section>
  );
}
