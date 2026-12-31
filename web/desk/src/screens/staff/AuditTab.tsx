import { Link, useSearchParams } from "react-router";
import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { EmptyState } from "../../components/EmptyState";
import { ErrorNote, SkeletonRows } from "../../components/TableStates";
import { formatWAT } from "../../lib/format";
import { getAudit, getStaff } from "./api";
import { ACTOR_KINDS, AREAS, type ActorKind, type Area, type AuditFilter } from "./types";

const AREA_LABEL: Record<Area, string> = { staff: "Staff accounts", customer: "Customers", line: "Lines", catalogue: "Plans and rates", voucher: "Vouchers", stock: "SIM and number imports", report: "Report downloads" };
const KIND_LABEL: Record<ActorKind, string> = { staff: "Any staff member", system: "The system", customer: "Customers (self-care)" };

// A day the person picked, as the moment it starts in Lagos. undefined for no day or not a date.
const dayStart = (day: string | null, plusDays = 0): number | undefined => {
  const ms = /^\d{4}-\d{2}-\d{2}$/.test(day ?? "") ? Date.parse(`${day}T00:00:00+01:00`) : NaN;
  return Number.isNaN(ms) || ms < 0 ? undefined : ms / 1000 + plusDays * 86_400;
};

// Who changed what across RatelDesk, newest first. Read-only. The filters live in the address, so a view can be shared.
export function AuditTab() {
  const [params, setParams] = useSearchParams();
  const area = AREAS.find((a) => a === params.get("area")), by = params.get("by") ?? "";
  const from = params.get("from"), to = params.get("to");
  const filter: AuditFilter = {
    area, actorKind: ACTOR_KINDS.find((k) => k === by), staffId: /^[1-9]\d{0,8}$/.test(by) ? Number(by) : undefined,
    from: dayStart(from), to: dayStart(to, 1), // the last day is included
  };
  const filtered = [area, by, from, to].some(Boolean);
  const staff = useQuery({ queryKey: ["staff"], queryFn: getStaff });
  const log = useInfiniteQuery({
    queryKey: ["audit", filter], queryFn: ({ pageParam }) => getAudit(filter, pageParam),
    initialPageParam: null as string | null, getNextPageParam: (last) => last.nextCursor,
  });
  const set = (name: string, value: string) => {
    const next = new URLSearchParams(params);
    if (value) next.set(name, value); else next.delete(name);
    setParams(next, { replace: true });
  };
  const entries = log.data?.pages.flatMap((p) => p.items) ?? [];

  return (
    <div className="stf-col">
      <div className="stf-filters">
        <div className="field"><label htmlFor="a-area">Kind of record</label>
          <select id="a-area" className="input" value={area ?? ""} onChange={(e) => set("area", e.target.value)}><option value="">All</option>{AREAS.map((a) => <option key={a} value={a}>{AREA_LABEL[a]}</option>)}</select></div>
        <div className="field"><label htmlFor="a-by">Changed by</label>
          <select id="a-by" className="input" value={by} onChange={(e) => set("by", e.target.value)}>
            <option value="">Everyone</option>{ACTOR_KINDS.map((k) => <option key={k} value={k}>{KIND_LABEL[k]}</option>)}
            {staff.data && <optgroup label="Staff member">{staff.data.map((s) => <option key={s.id} value={String(s.id)}>{s.name}</option>)}</optgroup>}
          </select></div>
        <div className="field"><label htmlFor="a-from">From (WAT)</label><input id="a-from" type="date" className="input" value={from ?? ""} max={to ?? undefined} onChange={(e) => set("from", e.target.value)} /></div>
        <div className="field"><label htmlFor="a-to">To, included (WAT)</label><input id="a-to" type="date" className="input" value={to ?? ""} min={from ?? undefined} onChange={(e) => set("to", e.target.value)} /></div>
        {filtered && <button type="button" className="btn btn--quiet" onClick={() => setParams({ tab: "audit" }, { replace: true })}>Clear filters</button>}
      </div>
      <section className="card stf-card" aria-busy={log.isFetching}>
        {log.isError && entries.length === 0 ? <ErrorNote onRetry={() => void log.refetch()}>The audit log could not be loaded.</ErrorNote> : (
          <div className="table-scroll"><table className="data-table">
            <thead><tr><th scope="col">Time (WAT)</th><th scope="col">Changed by</th><th scope="col">What happened</th><th scope="col">Record</th><th scope="col">Reason</th></tr></thead>
            <tbody>
              {log.isPending && <SkeletonRows columns={5} />}
              {entries.map((e) => (
                <tr key={e.id}>
                  <td>{formatWAT(e.at)}</td><td>{e.actor}</td>
                  <td className="stf-text"><b>{e.action}</b>{e.detail && <small className="muted">{e.detail}</small>}</td>
                  <td>{e.href ? <Link to={e.href}>{e.target}</Link> : e.target}</td>
                  <td className="stf-text">{e.reason || <span className="muted">None given</span>}</td>
                </tr>
              ))}
            </tbody>
          </table></div>
        )}
        {log.isSuccess && entries.length === 0 && <EmptyState title="No changes found.">{filtered ? "Try a wider range or clear the filters." : "Every change made in RatelDesk shows here."}</EmptyState>}
        {log.isFetchNextPageError && <ErrorNote onRetry={() => void log.fetchNextPage()}>The older entries could not be loaded.</ErrorNote>}
        {entries.length > 0 && !log.isFetchNextPageError && (
          <div className="stf-footer">
            {log.hasNextPage
              ? <button type="button" className="btn btn--outline btn--sm" disabled={log.isFetchingNextPage} onClick={() => void log.fetchNextPage()}>{log.isFetchingNextPage ? "Loading..." : "Show older entries"}</button>
              : <span className="muted">That is everything.</span>}
          </div>
        )}
      </section>
    </div>
  );
}
