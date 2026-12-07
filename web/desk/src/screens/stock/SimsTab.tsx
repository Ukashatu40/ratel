import { useQuery } from "@tanstack/react-query";
import { formatCount, formatWAT } from "../../lib/format";
import { useCan } from "../../lib/permissions";
import { getSimBatches, getSimSummary } from "./api";
import { ImportPanel } from "./ImportPanel";

export function SimsTab() {
  const summary = useQuery({ queryKey: ["stock", "sims", "summary"], queryFn: getSimSummary });
  const batches = useQuery({ queryKey: ["stock", "sims", "batches"], queryFn: getSimBatches });
  const s = summary.data;
  const manage = useCan()("manage_stock"); // only an admin adds SIMs (ADR 0014)
  return (
    <div className="stock-col">
      <div className="stock-counts">
        {([["In stock", s?.inStock], ["In use", s?.inUse], ["Retired", s?.retired]] as const).map(([label, n]) => (
          <div key={label} className="card"><div className="muted">{label}</div><div className="stock-count">{n === undefined ? "-" : formatCount(n)}</div></div>
        ))}
      </div>
      <div className="alert alert--warn"><b>SIM keys (Ki/OPc) never come through RatelDesk.</b> They go to RatelLink from the key file (scripts/sims/import-keys.sh). A SIM can be sold once it is in both.</div>
      {manage ? <ImportPanel /> : <p className="muted">Only an admin adds SIMs to stock.</p>}
      <section className="card stock-card">
        <h3>Recent SIM batches</h3>
        {batches.isError ? <div className="stock-message">Could not load batches. <button type="button" className="btn btn--sm" onClick={() => batches.refetch()}>Try again</button></div> : (
          <table className="data-table">
            <thead><tr><th>Batch</th><th>First added (WAT)</th><th>SIMs</th><th>In stock</th><th>In use</th></tr></thead>
            <tbody>
              {batches.isPending && <tr><td colSpan={5} className="muted">Loading...</td></tr>}
              {batches.data?.map((b) => (
                <tr key={b.batch}><td><b>{b.batch}</b></td><td>{formatWAT(b.firstAddedAt)}</td><td>{formatCount(b.total)}</td><td>{formatCount(b.inStock)}</td><td>{formatCount(b.inUse)}</td></tr>
              ))}
              {batches.data?.length === 0 && <tr><td colSpan={5} className="muted">No SIMs in stock yet.</td></tr>}
            </tbody>
          </table>
        )}
      </section>
    </div>
  );
}
