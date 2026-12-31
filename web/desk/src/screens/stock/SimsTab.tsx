import { useQuery } from "@tanstack/react-query";
import { EmptyState } from "../../components/EmptyState";
import { ErrorNote, SkeletonRows } from "../../components/TableStates";
import { formatCount, formatWATShort } from "../../lib/format";
import { useCan } from "../../lib/permissions";
import { getSimBatches, getSimSummary } from "./api";
import { ImportPanel } from "./ImportPanel";

export function SimsTab() {
  const summary = useQuery({ queryKey: ["stock", "sims", "summary"], queryFn: getSimSummary });
  const batches = useQuery({ queryKey: ["stock", "sims", "batches"], queryFn: getSimBatches });
  const s = summary.data;
  const manage = useCan()("manage_stock"); // only an admin adds SIMs (ADR 0014)
  return (
    <div className="page">
      <section className="card card--table" aria-busy={batches.isPending}>
        <div className="stock-head">
          <h2>SIM batches</h2>
          <p className="muted">
            {s ? <><b className="num">{formatCount(s.inStock)}</b> in stock, <b className="num">{formatCount(s.inUse)}</b> in use, <b className="num">{formatCount(s.retired)}</b> retired</>
              : summary.isError ? <>The totals could not be loaded. <button type="button" className="btn btn--quiet btn--sm" onClick={() => void summary.refetch()}>Try again</button></> : "Counting..."}
          </p>
        </div>
        {batches.isError ? <ErrorNote onRetry={() => void batches.refetch()}>The batches could not be loaded.</ErrorNote> : (
          <div className="table-scroll"><table className="data-table">
            <thead><tr><th scope="col">Batch</th><th scope="col">First added (WAT)</th><th scope="col" className="right">SIMs</th><th scope="col" className="right">In stock</th><th scope="col" className="right">In use</th></tr></thead>
            <tbody>
              {batches.isPending && <SkeletonRows columns={5} rows={3} />}
              {batches.data?.map((b) => (
                <tr key={b.batch}><td><b>{b.batch}</b></td><td className="num">{formatWATShort(b.firstAddedAt)}</td><td className="num right">{formatCount(b.total)}</td><td className="num right">{formatCount(b.inStock)}</td><td className="num right">{formatCount(b.inUse)}</td></tr>
              ))}
              {batches.data?.length === 0 && <tr><td colSpan={5}><EmptyState title="No SIMs in stock yet.">{manage ? "Import a batch file below." : "An admin imports SIM batches."}</EmptyState></td></tr>}
            </tbody>
          </table></div>
        )}
      </section>
      <div className="alert alert--warn"><b>SIM keys (Ki/OPc) never come through RatelDesk.</b> They go to RatelLink from the key file (scripts/sims/import-keys.sh). A SIM can be sold once it is in both.</div>
      {manage ? <ImportPanel /> : <p className="muted">Only an admin adds SIMs to stock.</p>}
    </div>
  );
}
