import { useState } from "react";
import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { useSearchParams } from "react-router";
import { EmptyState } from "../../components/EmptyState";
import { PageHeader } from "../../components/PageHeader";
import { SearchBox } from "../../components/SearchBox";
import { ErrorNote, SkeletonRows } from "../../components/TableStates";
import { Badge } from "../../components/ui";
import { CALL_RESULT, callResult, END_REASONS } from "../../lib/callResults";
import { formatCount, formatDuration, formatMsisdn, formatNaira, formatWATShort } from "../../lib/format";
import { useCan } from "../../lib/permissions";
import { calls, NETWORK_LABEL, NETWORK_NOTE, NETWORKS, TYPES, WRONG_NUMBER } from "../network/callWords";
import type { CallType } from "../network/types";
import { getCallRecords, getRecordsSummary } from "./api";
import { DEFAULT_PRESET, PRESETS, rangeProblem, rangeWords, todayInLagos, type Range } from "./days";
import { ExportDialog } from "./ExportDialog";
import type { CallRecord, Outcome, RecordFilter, RecordsSummary, RouteSummary, RouteTotals } from "./types";
import "./CallRecordsScreen.css";

// The Call records page (ADR 0023): which carrier each call went through, how each carrier is doing, and what each
// call costs under the tariff. Read only, whole Lagos days. A number being looked for stays out of the address bar and
// the browser's history; the days and the other filters live there, so a view can be shared and Back works.

const NO_ROUTE = "none"; // the filter's word for calls with no carrier
const routeName = (route: string | null) => route ?? "No carrier";
// One word for a direction: this table is wide, and the Network page's longer names would wrap every row.
const DIRECTION: Record<CallType, string> = { on_net: "On-net", outgoing: "Outgoing", incoming: "Incoming", other: "Short code", wrong_number: "Wrong number" };
const DIRECTION_LONG: Record<CallType, string> = { on_net: "On-net (Ratelplus to Ratelplus)", outgoing: "Outgoing (to other networks)", incoming: "Incoming (from other networks)", other: "Short code or unknown", wrong_number: "Wrong number dialled" };

// What a carrier's code usually means, in a few words. The code itself is always shown: these are a reading aid.
const CODE_WORDS: Record<number, string> = {
  403: "refused", 404: "number not found", 408: "no reply", 480: "no answer or unavailable", 484: "number incomplete", 486: "busy", 487: "caller hung up",
  500: "error", 502: "bad gateway", 503: "no capacity or out of service", 504: "timed out", 603: "declined",
};
const codeWords = (code: number) => (CODE_WORDS[code] ? `${code} (${CODE_WORDS[code]})` : String(code));

const percent = (part: number, whole: number) => Math.round((part * 100) / whole);
// 45s of talk is "0m 45s"; hours of it reads better as "3 h 12 min".
const talkTime = (seconds: number) => (seconds >= 3600 ? `${Math.floor(seconds / 3600)} h ${Math.floor((seconds % 3600) / 60)} min` : formatDuration(seconds));

function outcomeWords(route: string | null, o: Outcome): string {
  if (o.carrierCode !== null && route !== null) return `${route} answered ${codeWords(o.carrierCode)}`;
  if (o.sipCode !== null) return `${callResult(o.endReason).label}, code ${o.sipCode}`;
  return callResult(o.endReason).label;
}

function Share({ t }: { t: RouteTotals }) {
  if (t.calls === 0) return <span className="muted">No calls</span>;
  const share = percent(t.answered, t.calls);
  return (
    <div className="rec-share">
      <span className="rec-share__bar" aria-hidden="true"><i style={{ width: `${share}%` }} /></span>
      <span className="num">{share}%</span>
    </div>
  );
}

// One row for each carrier, side by side, so they can be compared and put beside an invoice. Choosing a carrier narrows
// the list of calls below to it; the figures keep showing every carrier.
function Carriers({ summary, chosen, onChoose }: { summary: RecordsSummary; chosen: string | undefined; onChoose: (route: string | undefined) => void }) {
  const row = (r: RouteSummary) => {
    const key = r.route ?? NO_ROUTE;
    const on = chosen === key;
    const top = r.outcomes[0];
    return (
      <tr key={key} className={on ? "rec-row--on" : undefined}>
        <th scope="row">
          <button type="button" className="rec-carrier" aria-pressed={on} onClick={() => onChoose(on ? undefined : key)}>{routeName(r.route)}</button>
          {r.route === null && <span className="muted rec-sub">Ratelplus to Ratelplus, a wrong number, or the carrier was not recorded</span>}
        </th>
        <td className="num right" data-label="Calls">{formatCount(r.calls)}</td>
        <td data-label="Answered"><Share t={r} /></td>
        <td className="num right" data-label="Talk time">{talkTime(r.seconds)}</td>
        <td className="num right" data-label="Average call">{r.answered === 0 ? <span className="muted">None</span> : formatDuration(Math.round(r.seconds / r.answered))}</td>
        <td className="num right" data-label="Rated">{formatNaira(r.ratedKobo)}</td>
        <td data-label="Most frequent failure">{top ? <><span className="muted num">{calls(top.calls)}:</span> {outcomeWords(r.route, top)}</> : <span className="muted">None</span>}</td>
      </tr>
    );
  };
  const t = summary.totals;
  return (
    <section className="card card--table" aria-labelledby="rec-carriers">
      <div className="rec-head">
        <h2 id="rec-carriers">Carriers compared</h2>
        <p className="muted">Choose a carrier to see only its calls below. Answered share is answered calls out of all calls the carrier was offered.</p>
      </div>
      <div className="table-scroll"><table className="data-table rec-carriers">
        <thead><tr>
          <th scope="col">Carrier</th><th scope="col" className="right">Calls</th><th scope="col">Answered</th><th scope="col" className="right">Talk time</th>
          <th scope="col" className="right">Average call</th><th scope="col" className="right">Rated</th><th scope="col">Most frequent failure</th>
        </tr></thead>
        <tbody>
          {summary.routes.map(row)}
          {summary.routes.length === 0 && <tr><td colSpan={7}><EmptyState title="No calls in these days.">Choose other days or clear the filters.</EmptyState></td></tr>}
        </tbody>
        {summary.routes.length > 1 && (
          <tfoot><tr>
            <th scope="row">All calls</th><td className="num right" data-label="Calls">{formatCount(t.calls)}</td><td data-label="Answered"><Share t={t} /></td>
            <td className="num right" data-label="Talk time">{talkTime(t.seconds)}</td>
            <td className="num right" data-label="Average call">{t.answered === 0 ? <span className="muted">None</span> : formatDuration(Math.round(t.seconds / t.answered))}</td>
            <td className="num right" data-label="Rated">{formatNaira(t.ratedKobo)}</td><td className="rec-empty" />
          </tr></tfoot>
        )}
      </table></div>
      {t.unrated > 0 && <p className="muted rec-foot" role="status">{calls(t.unrated)} not rated yet: the rated totals leave {t.unrated === 1 ? "it" : "them"} out. A call is rated about a minute after it arrives.</p>}
    </section>
  );
}

// "ICN 503, then MKEL 200": every carrier the call was offered to, with that carrier's own code.
function Route({ c }: { c: CallRecord }) {
  if (c.attempts.length === 0) return <span className="muted">{c.route ?? "None"}</span>;
  return (
    <span className="rec-route">
      {c.attempts.map((a, i) => (
        <span key={`${a.carrier}-${i}`}>{i > 0 && <span className="muted">, then </span>}<b>{a.carrier}</b>{a.sipCode !== null && <span className="num muted"> {a.sipCode}</span>}</span>
      ))}
    </span>
  );
}

function Rated({ c }: { c: CallRecord }) {
  if (c.ratedKobo === null || c.rateKoboPerMin === null) return <span className="muted">Not rated yet</span>;
  if (c.rateKoboPerMin === 0) return <span className="muted" title="The caller pays, and this caller is not charged by Ratelplus (another network, or a free number).">Nobody pays</span>;
  const tariff = c.tariffRevision === null ? "the settings' rates" : `tariff ${c.tariffRevision}`;
  return <span className={c.ratedKobo === 0 ? "muted" : undefined} title={`${formatNaira(c.rateKoboPerMin)} a minute, ${tariff}`}>{formatNaira(c.ratedKobo)}</span>;
}

const COLUMNS = 10;

function Records({ filter, narrowed }: { filter: RecordFilter; narrowed: boolean }) {
  const list = useInfiniteQuery({
    queryKey: ["call-records", "list", filter], queryFn: ({ pageParam }) => getCallRecords(filter, pageParam),
    initialPageParam: null as string | null, getNextPageParam: (last) => last.nextCursor,
  });
  const items = list.data?.pages.flatMap((p) => p.items) ?? [];
  if (list.isError && !list.data) return <ErrorNote onRetry={() => void list.refetch()}>The calls could not be loaded.</ErrorNote>;
  return (
    <>
      {list.isRefetchError && <ErrorNote onRetry={() => void list.refetch()}>The list could not be refreshed. It may be out of date.</ErrorNote>}
      <div className="table-scroll"><table className="data-table" aria-busy={list.isPending}>
        <thead><tr>
          <th scope="col">Start (WAT)</th><th scope="col">From</th><th scope="col">To</th><th scope="col">Direction</th><th scope="col">Network</th><th scope="col">Carrier</th>
          <th scope="col">Result</th><th scope="col" className="right">Talk time</th><th scope="col" className="right">Rated</th><th scope="col" className="right">Charged</th>
        </tr></thead>
        <tbody>
          {list.isPending && <SkeletonRows columns={COLUMNS} />}
          {items.map((c) => {
            const result = callResult(c.endReason);
            return (
              <tr key={c.callId}>
                <td className="num">{formatWATShort(c.startedAt)}</td>
                <td className="num">{formatMsisdn(c.from)}</td>
                <td className="num">{formatMsisdn(c.to)}</td>
                <td>{DIRECTION[c.type]}{c.wrongNumber !== null && <span className="rec-sub muted">{WRONG_NUMBER[c.wrongNumber]}</span>}</td>
                <td>{c.network !== null ? NETWORK_LABEL[c.network] : c.type === "on_net" ? "Ratelplus" : <span className="muted">None</span>}</td>
                <td><Route c={c} /></td>
                <td><Badge tone={result.tone}>{result.label}</Badge>{c.sipCode !== null && <span className="num muted rec-code"> {c.sipCode}</span>}</td>
                <td className="num right">{c.answeredAt === null ? <span className="muted">None</span> : formatDuration(c.seconds)}</td>
                <td className="num right"><Rated c={c} /></td>
                <td className="num right">{c.chargedKobo === null ? <span className="muted">Not charged</span> : formatNaira(c.chargedKobo)}</td>
              </tr>
            );
          })}
          {list.data && items.length === 0 && <tr><td colSpan={COLUMNS}><EmptyState title="No calls found.">{narrowed ? "Try other days or clear the filters." : "A call shows here a minute or two after it ends."}</EmptyState></td></tr>}
        </tbody>
      </table></div>
      <div className="pager">
        <span className="muted num">{calls(items.length)} shown, newest first</span>
        {list.isFetchNextPageError && <span role="alert">The older calls could not be loaded.</span>}
        {list.hasNextPage && <button type="button" className="btn btn--outline btn--sm" disabled={list.isFetchingNextPage} onClick={() => void list.fetchNextPage()}>{list.isFetchingNextPage ? "Loading..." : "Show older"}</button>}
      </div>
    </>
  );
}

type NumberMode = "ends" | "starts";
// What can be asked of the API for a typed number, or why not.
function numberFilter(typed: string, mode: NumberMode): { number?: string; prefix?: string; problem?: string } {
  const digits = typed.replace(/[\s()+-]/g, "");
  if (digits === "") return {};
  if (mode === "starts") return /^(0|234)\d{1,10}$/.test(digits) ? { prefix: digits } : { problem: "Type the start of a number as it is dialled, from 0 or 234: for example 0803." };
  return /^\d{4,15}$/.test(digits) ? { number: digits } : { problem: "Type at least 4 digits, numbers only." };
}

export default function CallRecordsScreen() {
  const mayExport = useCan()("export_calls");
  const [params, setParams] = useSearchParams();
  const [typed, setTyped] = useState("");
  const [mode, setMode] = useState<NumberMode>("ends");
  const [exporting, setExporting] = useState(false);

  const set = (changes: Record<string, string>) => {
    const next = new URLSearchParams(params);
    for (const [name, value] of Object.entries(changes)) { if (value) next.set(name, value); else next.delete(name); }
    setParams(next, { replace: true });
  };
  const today = todayInLagos();
  const custom = params.has("from") || params.has("to");
  const preset = PRESETS.find((p) => p.key === params.get("range")) ?? PRESETS.find((p) => p.key === DEFAULT_PRESET)!;
  const range: Range = custom ? { firstDay: params.get("from") ?? "", lastDay: params.get("to") ?? "" } : preset.range(today);
  const rangeError = rangeProblem(range);

  const result = params.get("result") ?? "";
  const type = TYPES.find((t) => t === params.get("type"));
  const network = NETWORKS.find((n) => n === params.get("network"));
  const route = params.get("route") ?? undefined;
  const number = numberFilter(typed, mode);
  const base: RecordFilter = { ...range, type, network, number: number.number, prefix: number.prefix, endReasons: END_REASONS.filter((r) => r === result) };
  const filter: RecordFilter = { ...base, route };
  const usable = rangeError === null && !number.problem;
  const narrowed = result !== "" || type !== undefined || network !== undefined || route !== undefined || typed !== "";

  // The figures leave the chosen carrier out of their own filter: choosing one must not make the others disappear.
  const summary = useQuery({ queryKey: ["call-records", "summary", base], queryFn: () => getRecordsSummary(base), enabled: usable });
  const clear = () => { setTyped(""); set({ result: "", type: "", network: "", route: "" }); };

  return (
    <div className="page">
      <PageHeader title="Call records" context="Every finished call with its carrier and what it costs under the tariff. Days are whole days in Lagos time.">
        {mayExport && <button type="button" className="btn" disabled={!usable} onClick={() => setExporting(true)}>Export CSV</button>}
      </PageHeader>

      <section className="card rec-days" aria-label="Days">
        <div className="rec-presets" role="group" aria-label="Quick ranges">
          {PRESETS.map((p) => (
            <button key={p.key} type="button" className={`chip${!custom && p.key === preset.key ? " chip--on" : ""}`} aria-pressed={!custom && p.key === preset.key}
              onClick={() => set({ range: p.key === DEFAULT_PRESET ? "" : p.key, from: "", to: "" })}>{p.label}</button>
          ))}
        </div>
        <div className="rec-dates">
          <div className="field"><label htmlFor="rec-from">From</label>
            <input id="rec-from" className="input" type="date" max={today} value={range.firstDay} aria-invalid={rangeError !== null} onChange={(e) => set({ range: "", from: e.target.value, to: range.lastDay })} /></div>
          <div className="field"><label htmlFor="rec-to">To</label>
            <input id="rec-to" className="input" type="date" max={today} value={range.lastDay} aria-invalid={rangeError !== null} onChange={(e) => set({ range: "", from: range.firstDay, to: e.target.value })} /></div>
        </div>
        {rangeError && <p className="field__error" role="alert">{rangeError}</p>}
      </section>

      {usable && summary.isPending && <div className="card skeleton" style={{ height: 160 }} aria-busy="true" />}
      {usable && summary.isError && <div className="card"><ErrorNote onRetry={() => void summary.refetch()}>{summary.data ? "The figures could not be refreshed. They may be out of date." : "The figures could not be loaded."}</ErrorNote></div>}
      {usable && summary.data && <Carriers summary={summary.data} chosen={route} onChoose={(r) => set({ route: r ?? "" })} />}

      <section className="card card--table" aria-labelledby="rec-calls">
        <div className="rec-head">
          <h2 id="rec-calls">{route === undefined ? "Calls" : `Calls through ${route === NO_ROUTE ? "no carrier" : route}`}, {rangeError ? "no days chosen" : rangeWords(range)}</h2>
          <div className="rec-filters">
            <SearchBox label="Search calls by phone number" placeholder={mode === "starts" ? "Start of a number, for example 0803" : "Number, or its last 4 digits"} value={typed} onSearch={setTyped} />
            <select className="input" aria-label="How the number is matched" value={mode} onChange={(e) => setMode(e.target.value as NumberMode)}>
              <option value="ends">Whole number or its end</option><option value="starts">Number starts with</option>
            </select>
            <select className="input" aria-label="Result" value={result} onChange={(e) => set({ result: e.target.value })}>
              <option value="">Any result</option>{END_REASONS.map((r) => <option key={r} value={r}>{CALL_RESULT[r].label}</option>)}
            </select>
            <select className="input" aria-label="Direction" value={type ?? ""} onChange={(e) => set({ type: e.target.value })}>
              <option value="">Any direction</option>{TYPES.map((t) => <option key={t} value={t}>{DIRECTION_LONG[t]}</option>)}
            </select>
            <select className="input" aria-label="Network" value={network ?? ""} onChange={(e) => set({ network: e.target.value })}>
              <option value="">Any network</option>{NETWORKS.map((n) => <option key={n} value={n}>{NETWORK_LABEL[n]}</option>)}
            </select>
            {narrowed && <button type="button" className="btn btn--quiet" onClick={clear}>Clear filters</button>}
          </div>
          {number.problem && <p className="field__error" role="alert">{number.problem}</p>}
        </div>
        {usable && <Records filter={filter} narrowed={narrowed} />}
      </section>

      <details className="card rec-limits">
        <summary>What this page cannot tell you</summary>
        <ul>
          <li><b>Rated is not money taken.</b> It is what a call costs under the tariff in force when it started. Charged is the money taken from airtime, and stays empty while call charging is off.</li>
          <li><b>Our seconds are not a carrier's billed seconds.</b> They are counted from our call server's records, so allow a small difference when comparing with an invoice.</li>
          <li><b>Calls received before 31 December 2026 show no carrier.</b> It was not recorded which carrier they came from. Calls made before then were named by hand, and a few our own network refused are counted against the carrier.</li>
          <li><b>The network is not the carrier.</b> The network is who the other number belongs to, such as MTN. The carrier is who we hand the call to, or get it from. {NETWORK_NOTE}</li>
          <li><b>A call that never left our network has no carrier,</b> such as a misdialled number. A call refused before it reached the call server leaves no record at all.</li>
          <li><b>What a carrier charges us is not here.</b> Carrier rates are not in the system.</li>
        </ul>
      </details>

      {exporting && <ExportDialog filter={filter} onClose={() => setExporting(false)} />}
    </div>
  );
}
