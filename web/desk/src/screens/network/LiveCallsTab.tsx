import { useQuery } from "@tanstack/react-query";
import { useSearchParams } from "react-router";
import { BarChart } from "../../components/charts/charts";
import { EmptyState } from "../../components/EmptyState";
import { KeyFigure } from "../../components/KeyFigure";
import { ErrorNote } from "../../components/TableStates";
import { Tabs } from "../../components/Tabs";
import { Badge } from "../../components/ui";
import { formatAgo, formatCount, formatDuration, formatMsisdn, formatWATShort } from "../../lib/format";
import { getCallsSummary, getLiveCalls } from "./api";
import { barNames, calls, callTypeWords, EVERY, MAY_BE_OVER_AFTER, NETWORK_LABEL, NETWORK_NOTE, PERIODS, TYPE_LABEL } from "./callWords";
import type { CallsSummary, CallType, LiveCalls } from "./types";

// Who is on a call now, and the most calls at once (ADR 0022). Personal data at this very moment: read only, no export.
// The voice VM lists its answered calls every minute. When it goes quiet the page says it does not know, never zero.

function NowFigures({ live, total }: { live: LiveCalls; total: number }) {
  const of = (type: CallType) => live.byType.find((t) => t.type === type)?.calls ?? 0;
  const other = of("other");
  // "MTN 3, Airtel 1": which networks the calls are on.
  const split = (way: "outgoing" | "incoming") =>
    live.byNetwork.filter((n) => n[way] > 0).map((n) => `${NETWORK_LABEL[n.network]} ${formatCount(n[way])}`).join(", ") || "Through the carrier";
  return (
    <div className="figures">
      <KeyFigure label="Calls now" value={formatCount(total)} context={other > 0 ? `${formatCount(other)} to a short code or unknown` : "Answered and not ended"} />
      <KeyFigure label={TYPE_LABEL.on_net} value={formatCount(of("on_net"))} context="Inside our network" />
      <KeyFigure label={TYPE_LABEL.outgoing} value={formatCount(of("outgoing"))} context={split("outgoing")} />
      <KeyFigure label={TYPE_LABEL.incoming} value={formatCount(of("incoming"))} context={split("incoming")} />
    </div>
  );
}

function LiveList({ live, total }: { live: LiveCalls; total: number }) {
  return (
    <section className="card card--table">
      <div className="net-head">
        <h2>On a call now</h2>
        <p className="muted">Not shown: phones that are still ringing. A call whose hang-up was never recorded stays here for up to 6 hours: one longer than 2 hours is marked “May be over”. {NETWORK_NOTE}</p>
      </div>
      {total === 0 ? <EmptyState title="Nobody is on a call.">A call shows here up to a minute after it is answered.</EmptyState> : (
        <div className="table-scroll"><table className="data-table">
          <thead><tr>
            <th scope="col">Answered (WAT)</th><th scope="col">From</th><th scope="col">To</th><th scope="col">Type</th><th scope="col" className="right">Talking for</th>
          </tr></thead>
          <tbody>{live.items.map((c) => {
            const talking = Math.max(0, live.generatedAt - c.answeredAt);
            return (
            <tr key={c.callId}>
              <td className="num">{formatWATShort(c.answeredAt)}</td>
              <td className="num">{formatMsisdn(c.from)}</td>
              <td className="num">{formatMsisdn(c.to)}</td>
              <td>{callTypeWords(c.type, c.network)}</td>
              <td className="num right">{talking > MAY_BE_OVER_AFTER && <><Badge tone="amber">May be over</Badge>{" "}</>}{formatDuration(talking)}</td>
            </tr>
            );
          })}</tbody>
        </table></div>
      )}
      {total > live.items.length && <div className="pager"><span className="muted">The latest {formatCount(live.items.length)} of {calls(total)}.</span></div>}
    </section>
  );
}

function Now() {
  const { data, isPending, isError, refetch } = useQuery({ queryKey: ["network", "live"], queryFn: getLiveCalls, refetchInterval: EVERY });
  if (isPending) return <div className="card skeleton" style={{ height: 120 }} aria-busy="true" />;
  if (!data) return <div className="card"><ErrorNote onRetry={() => void refetch()}>The calls going on now could not be loaded.</ErrorNote></div>;
  return (
    <>
      {isError && <ErrorNote onRetry={() => void refetch()}>The live calls could not be refreshed. They may be out of date.</ErrorNote>}
      {data.calls === null ? (
        <div className="alert alert--warn" role="alert">
          <b>How many calls are going on is not known.</b>{" "}
          {data.reportedAt === null ? "The voice VM has never sent its live calls." : `The voice VM last sent its live calls ${formatAgo(data.generatedAt - data.reportedAt)}.`}{" "}
          Check ratel-meter-calls on the voice VM. Calls may still be working.
        </div>
      ) : (
        <>
          {data.reportedAt !== null && <p className="muted net-hint">As the voice VM saw it {formatAgo(data.generatedAt - data.reportedAt)}.</p>}
          <NowFigures live={data} total={data.calls} />
          <LiveList live={data} total={data.calls} />
        </>
      )}
    </>
  );
}

function Most({ s, words }: { s: CallsSummary; words: string }) {
  const names = barNames(s);
  const said = s.bars.flatMap((b, i) => (b.mostAtOnce > 0 ? [`${names[i].name}: ${b.mostAtOnce}`] : [])).join("; ");
  return (
    <div className="net-calls">
      <section className="card">
        <h2>Most calls at once (WAT)</h2>
        <p className="muted net-hint">{s.mostAtOnce === 0 ? `Nobody talked in ${words}.` : `At most ${formatCount(s.mostAtOnce)} at the same moment in ${words}.`} Ringing is not counted.</p>
        <BarChart label={said || "No calls in this period"} values={s.bars.map((b) => b.mostAtOnce)} labels={names.map((n) => n.label)} height={200} showValues />
      </section>
      <section className="card">
        <h2>Most at once, by type</h2>
        <table className="data-table net-mini">
          <thead><tr><th scope="col">Type</th><th scope="col" className="right">Most at once</th></tr></thead>
          <tbody>{s.byType.filter((t) => t.type !== "wrong_number").map((t) => <tr key={t.type}><td>{TYPE_LABEL[t.type]}</td><td className="num right">{formatCount(t.mostAtOnce)}</td></tr>)}</tbody>
        </table>
        <p className="muted net-hint">Each type at its own busiest moment, so they do not add up to the total.</p>
      </section>
    </div>
  );
}

export function LiveCallsTab() {
  const [params, setParams] = useSearchParams();
  const period = PERIODS.find((p) => p.key === params.get("period")) ?? PERIODS[0];
  const summary = useQuery({ queryKey: ["network", "calls-summary", period.key], queryFn: () => getCallsSummary(period.key), refetchInterval: EVERY });
  return (
    <>
      <Now />
      <Tabs label="Period" items={PERIODS} value={period.key} onChange={(key) => setParams(key === "hour" ? { tab: "live" } : { tab: "live", period: key }, { replace: true })} />
      {summary.isPending && <div className="card skeleton" style={{ height: 120 }} aria-busy="true" />}
      {summary.isError && <div className="card"><ErrorNote onRetry={() => void summary.refetch()}>{summary.data ? "The busiest moments could not be refreshed. They may be out of date." : "The busiest moments could not be loaded."}</ErrorNote></div>}
      {summary.data && <Most s={summary.data} words={period.words} />}
    </>
  );
}
