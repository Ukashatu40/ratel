import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router";
import { AreaChart } from "../../components/charts/charts";
import { KeyFigure } from "../../components/KeyFigure";
import { PageHeader } from "../../components/PageHeader";
import { ErrorNote } from "../../components/TableStates";
import { formatCount, formatLongDate, formatNaira, weekdayShort } from "../../lib/format";
import { useCan } from "../../lib/permissions";
import { getDashboard } from "./api";
import { AttentionTable } from "./AttentionTable";
import type { DashboardData, LineState } from "./types";
import "./DashboardScreen.css";

// The same colours as a line's state everywhere else (components/ui.tsx): red is for suspended only.
const STATES: { state: LineState; label: string; color: string }[] = [
  { state: "active", label: "Active", color: "#008751" },
  { state: "out_of_data", label: "Out of data", color: "#ffcc00" },
  { state: "expired", label: "Plan expired", color: "#b88a00" },
  { state: "suspended", label: "Suspended", color: "#e4002b" },
  { state: "awaiting_activation", label: "Awaiting activation", color: "#4f7bd0" },
  { state: "terminated", label: "Terminated", color: "#94a3b8" },
];

// Today's top-ups against yesterday's. No yesterday means no percentage (not a division by zero).
function topupContext(d: DashboardData): string {
  if (d.topupsYesterdayKobo === 0) return d.topupsTodayKobo === 0 ? "No top-ups yet today" : "No top-ups yesterday";
  const change = ((d.topupsTodayKobo - d.topupsYesterdayKobo) / d.topupsYesterdayKobo) * 100;
  return `${change >= 0 ? "Up" : "Down"} ${Math.abs(change).toFixed(1)}% on yesterday`;
}

// Four figures, each a count the API gives and a way to the list behind it. No trend lines: RatelBSS keeps no daily
// history of line counts (TODO(PRD)).
function Figures({ d, total }: { d: DashboardData; total: number }) {
  return (
    <div className="figures">
      <KeyFigure label="Active SIMs" to="/lines" value={formatCount(d.counts.active + d.counts.out_of_data + d.counts.expired)} context={`of ${formatCount(total)} lines`} />
      <KeyFigure label="Out of data" to="/lines?state=out_of_data" value={formatCount(d.counts.out_of_data)} context="Allowance used up before the plan ended" />
      <KeyFigure label="Waiting for KYC" to="/customers?kyc=pending" value={formatCount(d.kycPending)} context="Customers whose identity is not checked yet" />
      <KeyFigure label="Top-ups today" to="/finance/wallet" value={formatNaira(d.topupsTodayKobo)} context={`Since 00:00 WAT. ${topupContext(d)}`} />
    </div>
  );
}

// Lines by state as one bar: six states with one much larger than the rest read poorly as a ring. The list under it is
// the data; the bar is its picture.
function LinesByState({ d, total }: { d: DashboardData; total: number }) {
  return (
    <section className="card">
      <h2>Lines by state</h2>
      <p className="muted">{formatCount(total)} lines in all</p>
      {total > 0 && (
        <div className="dash-bar" aria-hidden="true">
          {STATES.filter((s) => d.counts[s.state] > 0).map((s) => <span key={s.state} style={{ flexGrow: d.counts[s.state], background: s.color }} />)}
        </div>
      )}
      <ul className="dash-legend">
        {STATES.map((s) => (
          <li key={s.state}>
            <i style={{ background: s.color }} aria-hidden="true" />
            <Link to={`/lines?state=${s.state}`}>{s.label}</Link>
            <b className="num">{formatCount(d.counts[s.state])}</b>
          </li>
        ))}
      </ul>
    </section>
  );
}

export default function DashboardScreen() {
  const can = useCan();
  const { data, isPending, isError, refetch } = useQuery({ queryKey: ["dashboard"], queryFn: getDashboard, refetchInterval: 60_000 });
  const [now] = useState(() => new Date()); // fixed for this visit; the top bar's clock keeps ticking
  const total = data ? STATES.reduce((s, x) => s + data.counts[x.state], 0) : 0;

  return (
    <div className="page">
      <PageHeader title="Dashboard" context={formatLongDate(now)}>
        {can("create_line") && <Link to="/sales/activate" className="btn">Sell SIM</Link>}
      </PageHeader>

      {isPending && (
        <div aria-busy="true" aria-label="Loading the dashboard" className="page">
          <div className="card skeleton" style={{ height: 88 }} />
          <div className="card skeleton" style={{ height: 220 }} />
        </div>
      )}
      {isError && <div className="card"><ErrorNote onRetry={() => void refetch()}>The dashboard could not be loaded.</ErrorNote></div>}

      {data && (
        <>
          <Figures d={data} total={total} />
          <div className="dash__charts">
            <section className="card">
              <h2>Top-ups, last 7 days</h2>
              <p className="muted">Naira per day, in thousands</p>
              {data.topupsLast7Days.every((p) => p.amountKobo === 0) && <p className="muted" role="status">No top-ups in the last 7 days.</p>}
              <AreaChart label={`Top-ups per day: ${data.topupsLast7Days.map((p) => `${weekdayShort(p.date)} ${formatNaira(p.amountKobo)}`).join(", ")}`} values={data.topupsLast7Days.map((p) => p.amountKobo)} labels={data.topupsLast7Days.map((p) => weekdayShort(p.date))} formatTick={(kobo) => `${Math.round(kobo / 100 / 1000)}k`} height={195} />
            </section>
            <LinesByState d={data} total={total} />
          </div>
          <AttentionTable items={data.attention} />
        </>
      )}
    </div>
  );
}
