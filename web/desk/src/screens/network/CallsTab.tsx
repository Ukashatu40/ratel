import { useState } from "react";
import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { useSearchParams } from "react-router";
import { GroupedBarChart } from "../../components/charts/charts";
import { EmptyState } from "../../components/EmptyState";
import { KeyFigure } from "../../components/KeyFigure";
import { SearchBox } from "../../components/SearchBox";
import { ErrorNote, SkeletonRows } from "../../components/TableStates";
import { Tabs } from "../../components/Tabs";
import { Badge } from "../../components/ui";
import { CALL_RESULT, callResult, END_REASONS, type EndReason } from "../../lib/callResults";
import { formatAgo, formatCount, formatDuration, formatMsisdn, formatWATShort } from "../../lib/format";
import { getCallsSummary, getNetwork, getNetworkCalls } from "./api";
import { barNames, calls, callTypeWords, EVERY, NETWORK_LABEL, NETWORK_NOTE, NETWORKS, PERIODS, TYPE_LABEL, TYPES, WRONG_NUMBER } from "./callWords";
import type { CallFilter, CallsSummary, CallTotals, NetworkView } from "./types";

// Are calls getting through? (ADR 0021.) Finished calls only, up to 7 days, with both numbers: personal data, so there
// is no export, and a number being looked for stays out of the address bar and the browser's history.

const PROBLEMS: EndReason[] = ["failed", "unavailable"];
const AGENT = "ratel-meter-calls"; // the service on the voice VM that sends the calls

const share = (part: number, whole: number) => (whole === 0 ? "No calls" : `${Math.round((part * 100) / whole)}% of calls`);

// A stopped agent must never look like a quiet night, so anything but "active" is said out loud.
function agentProblem(network: NetworkView | undefined, failed: boolean): string | null {
  if (!network) return failed ? "RatelDesk could not check whether calls are still being collected." : null;
  const voice = network.hosts.find((h) => h.host === "voice");
  if (!voice || voice.stale) return "The voice VM is silent, so new calls may not be arriving.";
  const agent = voice.services.find((s) => s.name === AGENT);
  if (!agent) return "The voice VM does not report the service that collects calls.";
  return agent.state === "active" ? null : `The service that collects calls (${AGENT}) is ${agent.state} on the voice VM.`;
}

function Freshness({ s }: { s: CallsSummary }) {
  const network = useQuery({ queryKey: ["network"], queryFn: getNetwork, refetchInterval: EVERY });
  const problem = agentProblem(network.data, network.isError);
  const last = s.lastRecordAt === null ? "No call record has arrived yet." : `The last call record arrived ${formatAgo(s.generatedAt - s.lastRecordAt)}.`;
  if (problem) return <div className="alert alert--warn" role="alert"><b>These figures may be out of date.</b> {problem} {last}</div>;
  return <p className="muted net-hint">{last}</p>;
}

function Health({ h }: { h: CallsSummary["health"] }) {
  const window = `in the last ${h.minutes} minutes`;
  if (h.state === "failing") return (
    <div className="alert alert--danger" role="alert">
      <b>Calls are failing.</b> {formatCount(h.notReached)} of {calls(h.calls)} {window} did not get through. Look at the network and the code below to see where.
    </div>
  );
  if (h.state === "too_few") return <p className="muted net-hint">{h.calls === 0 ? "No calls" : `Only ${calls(h.calls)}`} {window}: too few to say whether calls are failing.</p>;
  return <p className="muted net-hint">{formatCount(h.calls - h.notReached)} of {calls(h.calls)} {window} got through.</p>;
}

function Figures({ t }: { t: CallTotals }) {
  return (
    <div className="figures">
      <KeyFigure label="Calls" value={formatCount(t.calls)} context="Finished calls" />
      <KeyFigure label="Answered" value={formatCount(t.answered)} context={share(t.answered, t.calls)} />
      <KeyFigure label="Reached the other phone" value={formatCount(t.reached)} context="Answered, declined, no reply or hung up" />
      <KeyFigure label="Did not get through" value={formatCount(t.notReached)} context={t.notReached > 0 ? <Badge tone="amber">{share(t.notReached, t.calls)}</Badge> : share(0, t.calls)} />
    </div>
  );
}

function OverTime({ s }: { s: CallsSummary }) {
  const names = barNames(s);
  const said = s.bars.flatMap((b, i) => (b.reached + b.notReached > 0 ? [`${names[i].name}: ${b.reached} got through, ${b.notReached} did not`] : [])).join("; ");
  return (
    <section className="card">
      <h2>Calls over time (WAT)</h2>
      <GroupedBarChart label={said || "No calls in this period"} a={s.bars.map((b) => b.reached)} b={s.bars.map((b) => b.notReached)}
        labels={names.map((n) => n.label)} height={200} colors={["#00338d", "#d92d20"]} />
      <div className="net-legend"><span><i style={{ background: "#00338d" }} />Got through</span><span><i style={{ background: "#d92d20" }} />Did not</span></div>
    </section>
  );
}

// How many calls went one way, and how many of them did not get through.
function Way({ t, colSpan }: { t: CallTotals; colSpan?: number }) {
  return (
    <td className="num right" colSpan={colSpan}>
      {formatCount(t.calls)}
      {t.notReached > 0 && <span className="net-missed">{formatCount(t.notReached)} did not get through</span>}
    </td>
  );
}

function Breakdown({ s }: { s: CallsSummary }) {
  const wrong = s.byType.find((t) => t.type === "wrong_number")?.calls ?? 0;
  return (
    <section className="card">
      <h2>By network</h2>
      <table className="data-table net-mini">
        <thead><tr><th scope="col">Network</th><th scope="col" className="right">Calls to it</th><th scope="col" className="right">Calls from it</th></tr></thead>
        <tbody>
          {s.byNetwork.map((n) => <tr key={n.network}><th scope="row">{NETWORK_LABEL[n.network]}</th><Way t={n.outgoing} /><Way t={n.incoming} /></tr>)}
          {s.byType.filter((t) => t.type === "on_net" || (t.type === "other" && t.calls > 0)).map((t) => (
            <tr key={t.type}><th scope="row">{TYPE_LABEL[t.type]}</th><Way t={t} colSpan={2} /></tr>
          ))}
          {wrong > 0 && <tr><th scope="row">{TYPE_LABEL.wrong_number}</th><td className="num right" colSpan={2}>{formatCount(wrong)}</td></tr>}
        </tbody>
      </table>
      <p className="muted net-hint">{NETWORK_NOTE}</p>
      {wrong > 0 && <p className="muted net-hint">A wrong number is our customer's mistake, and the call never left our network. It counts as a call that did not get through, but never towards "Calls are failing".</p>}
      <h2>Codes of calls that did not get through</h2>
      {s.codes.length === 0 ? <p className="muted">None in this period.</p> : (
        <ul className="net-services">{s.codes.map((c) => (
          <li key={`${c.sipCode}-${c.endReason}`}><span><b className="num">{c.sipCode ?? "Not recorded"}</b> {callResult(c.endReason).label}</span><b className="num">{formatCount(c.calls)}</b></li>
        ))}</ul>
      )}
    </section>
  );
}

function CallList({ filter, narrowed }: { filter: CallFilter; narrowed: boolean }) {
  const list = useInfiniteQuery({
    queryKey: ["network", "calls", filter], queryFn: ({ pageParam }) => getNetworkCalls(filter, pageParam),
    initialPageParam: null as string | null, getNextPageParam: (last) => last.nextCursor,
    refetchInterval: (q) => ((q.state.data?.pages.length ?? 0) > 1 ? false : EVERY), // reading older calls: hold still
  });
  const items = list.data?.pages.flatMap((p) => p.items) ?? [];
  if (list.isError && !list.data) return <ErrorNote onRetry={() => void list.refetch()}>The calls could not be loaded.</ErrorNote>;
  return (
    <>
      {list.isRefetchError && <ErrorNote onRetry={() => void list.refetch()}>The list could not be refreshed. It may be out of date.</ErrorNote>}
      <div className="table-scroll"><table className="data-table" aria-busy={list.isPending}>
        <thead><tr>
          <th scope="col">Start (WAT)</th><th scope="col">From</th><th scope="col">To</th><th scope="col">Type</th>
          <th scope="col" className="right">Rang for</th><th scope="col" className="right">Talk time</th><th scope="col">Result</th><th scope="col">Code</th>
        </tr></thead>
        <tbody>
          {list.isPending && <SkeletonRows columns={8} />}
          {items.map((c) => {
            const result = callResult(c.endReason);
            return (
              <tr key={c.callId}>
                <td className="num">{formatWATShort(c.startedAt)}</td>
                <td className="num">{formatMsisdn(c.from)}</td>
                <td className="num">{formatMsisdn(c.to)}</td>
                <td>{callTypeWords(c.type, c.network)}{c.wrongNumber !== null && <span className="net-wrong">{WRONG_NUMBER[c.wrongNumber]}</span>}</td>
                <td className="num right">{formatDuration((c.answeredAt ?? c.endedAt) - c.startedAt)}</td>
                <td className="num right">{c.answeredAt === null ? <span className="muted">None</span> : formatDuration(c.endedAt - c.answeredAt)}</td>
                <td><Badge tone={result.tone}>{result.label}</Badge></td>
                <td className="num">{c.sipCode ?? <span className="muted">Not recorded</span>}</td>
              </tr>
            );
          })}
          {list.data && items.length === 0 && <tr><td colSpan={8}><EmptyState title="No calls found.">{narrowed ? "Try a longer period or clear the filters." : "A call shows here a minute or two after it ends."}</EmptyState></td></tr>}
        </tbody>
      </table></div>
      <div className="pager">
        <span className="muted num">{calls(items.length)} shown{(list.data?.pages.length ?? 0) > 1 ? ". The list does not refresh while older calls are open" : ""}</span>
        {list.isFetchNextPageError && <span role="alert">The older calls could not be loaded.</span>}
        {list.hasNextPage && <button type="button" className="btn btn--outline btn--sm" disabled={list.isFetchingNextPage} onClick={() => void list.fetchNextPage()}>{list.isFetchingNextPage ? "Loading..." : "Show older"}</button>}
      </div>
    </>
  );
}

export function CallsTab() {
  const [params, setParams] = useSearchParams();
  const [typed, setTyped] = useState("");
  const period = PERIODS.find((p) => p.key === params.get("period")) ?? PERIODS[0];
  const result = params.get("result") ?? "";
  const type = TYPES.find((t) => t === params.get("type"));
  const network = NETWORKS.find((n) => n === params.get("network"));
  const set = (name: string, value: string) => {
    const next = new URLSearchParams(params);
    if (value) next.set(name, value); else next.delete(name);
    setParams(next, { replace: true });
  };
  const summary = useQuery({ queryKey: ["network", "calls-summary", period.key], queryFn: () => getCallsSummary(period.key), refetchInterval: EVERY });

  const digits = typed.replace(/[\s()+-]/g, "");
  const usable = /^\d{4,15}$/.test(digits);
  const filter: CallFilter = {
    period: period.key, type, network, number: usable ? digits : undefined,
    endReasons: result === "problems" ? PROBLEMS : END_REASONS.filter((r) => r === result),
  };
  const narrowed = filter.endReasons.length > 0 || type !== undefined || network !== undefined || typed !== "";
  const clear = () => { setTyped(""); setParams(period.key === "hour" ? { tab: "calls" } : { tab: "calls", period: period.key }, { replace: true }); };

  return (
    <>
      <Tabs label="Period" items={PERIODS} value={period.key} onChange={(key) => set("period", key === "hour" ? "" : key)} />
      {summary.isPending && <div className="card skeleton" style={{ height: 120 }} aria-busy="true" />}
      {summary.isError && <div className="card"><ErrorNote onRetry={() => void summary.refetch()}>{summary.data ? "The figures could not be refreshed. They may be out of date." : "The figures could not be loaded."}</ErrorNote></div>}
      {summary.data && (
        <>
          <Health h={summary.data.health} />
          <Freshness s={summary.data} />
          <Figures t={summary.data.totals} />
          <div className="net-calls"><OverTime s={summary.data} /><Breakdown s={summary.data} /></div>
        </>
      )}
      <section className="card card--table">
        <div className="net-head">
          <h2>Calls in {period.words}</h2>
          <p className="muted">Not shown: calls still going on (see Live calls), calls refused before they reached the call server (no airtime, or a phone not registered), and sound quality.</p>
          <div className="net-filters">
            <SearchBox label="Search calls by phone number" placeholder="Number, or its last 4 digits" value={typed} onSearch={setTyped} />
            <select className="input" aria-label="Result" value={result} onChange={(e) => set("result", e.target.value)}>
              <option value="">Any result</option><option value="problems">Did not get through</option>
              {END_REASONS.map((r) => <option key={r} value={r}>{CALL_RESULT[r].label}</option>)}
            </select>
            <select className="input" aria-label="Type" value={type ?? ""} onChange={(e) => set("type", e.target.value)}>
              <option value="">Any type</option>{TYPES.map((t) => <option key={t} value={t}>{TYPE_LABEL[t]}</option>)}
            </select>
            <select className="input" aria-label="Network" value={network ?? ""} onChange={(e) => set("network", e.target.value)}>
              <option value="">Any network</option>{NETWORKS.map((n) => <option key={n} value={n}>{NETWORK_LABEL[n]}</option>)}
            </select>
            {narrowed && <button type="button" className="btn btn--quiet" onClick={clear}>Clear filters</button>}
          </div>
          {typed !== "" && !usable && <p className="field__error" role="alert">Type at least 4 digits, numbers only.</p>}
        </div>
        {(typed === "" || usable) && <CallList filter={filter} narrowed={narrowed} />}
      </section>
    </>
  );
}
