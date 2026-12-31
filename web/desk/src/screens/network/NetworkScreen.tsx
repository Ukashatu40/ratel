import { useQuery } from "@tanstack/react-query";
import { useSearchParams } from "react-router";
import { EmptyState } from "../../components/EmptyState";
import { KeyFigure } from "../../components/KeyFigure";
import { PageHeader } from "../../components/PageHeader";
import { ErrorNote } from "../../components/TableStates";
import { Tabs } from "../../components/Tabs";
import { Badge, type Tone } from "../../components/ui";
import { formatAgo as ago, formatCount, formatWAT, formatWATShort } from "../../lib/format";
import { useCan } from "../../lib/permissions";
import { getLiveCalls, getNetwork } from "./api";
import { CallsTab } from "./CallsTab";
import { EVERY } from "./callWords";
import { LiveCallsTab } from "./LiveCallsTab";
import type { Enb, HostName, HostReport, NetworkView, VolteDrop } from "./types";
import "./NetworkScreen.css";

// The Network page (ADR 0014), its Calls tab (ADR 0021) and its Live calls tab (ADR 0022): read only. The first tab shows what core-cp, core-up and the voice VM last reported, every 15 seconds.
// Nothing here changes the network; restarts and fixes stay on the terminal, with backups.

const HOST_LABEL: Record<HostName, string> = { "core-cp": "core-cp (MME, SMF, HSS, PCRF)", "core-up": "core-up (UPF)", voice: "Voice VM (IMS, SMS)" };
const GOOD = new Set(["active", "running"]);
const BAD = new Set(["failed", "inactive", "exited", "dead", "unknown"]);

const count = (n: number | null | undefined) => (n === null || n === undefined ? "Not known" : formatCount(n));
const serviceTone = (state: string): Tone => (GOOD.has(state) ? "green" : BAD.has(state) ? "red" : "amber");

function EnbBadge({ enb }: { enb: Enb }) {
  if (enb.up === null) return <Badge tone="grey">Never connected</Badge>;
  return enb.up ? <Badge tone="green">Up</Badge> : <Badge tone="red">Down</Badge>;
}

function Silent({ hosts, now }: { hosts: HostReport[]; now: number }) {
  const silent = hosts.filter((h) => h.stale);
  if (silent.length === 0) return null;
  return (
    <div className="alert alert--danger" role="alert">
      {silent.map((h) => (
        <div key={h.host}>
          <b>{h.host}</b> {h.reportedAt === null ? "has never reported." : `has not reported since ${formatWAT(h.reportedAt)} (${ago(now - h.reportedAt)}).`}{" "}
          Its numbers show as unknown until it reports again.
        </div>
      ))}
    </div>
  );
}

// Phones that lost their registration for calls cannot receive calls, though they still show signal and browse.
function VolteDropAlert({ drop, now, registered }: { drop: VolteDrop | null; now: number; registered: number | null | undefined }) {
  if (drop === null) return null;
  return (
    <div className="alert alert--danger" role="alert">
      <b>Phones lost their registration for calls.</b> VoLTE registered fell from {formatCount(drop.fromCount)} to {formatCount(drop.lowest)} at{" "}
      {formatWAT(drop.since)} ({ago(now - drop.since)}); {count(registered)} now. They cannot receive calls until they register again. Usually an
      IMS restart (S-CSCF or P-CSCF): phones come back by themselves within the hour, or at once with an airplane-mode toggle. Check the voice
      VM's containers below.
    </div>
  );
}

// Four figures in a row. A number a silent VM would have reported shows as "Not known", never as zero.
function Figures({ v }: { v: NetworkView }) {
  // The Live calls tab's number, one per call. The P-CSCF's own counter (calls_active) sees both legs of a call between
  // two of our phones, so the two could differ; it is for those who may not read calls.
  const mayReadCalls = useCan()("read_calls");
  const live = useQuery({ queryKey: ["network", "live"], queryFn: getLiveCalls, refetchInterval: EVERY, enabled: mayReadCalls });
  const c = v.counters;
  const known = v.enbs.filter((e) => e.up !== null);
  const up = v.enbs.filter((e) => e.up === true).length;
  const down = known.length - up;
  const volteGap = c.volte_registered !== null && c.phones_attached !== null && c.volte_registered < c.phones_attached;
  return (
    <div className="figures">
      <KeyFigure label="eNBs up" value={`${up} of ${v.enbs.length}`} context={down > 0 ? <Badge tone="red">{down} down</Badge> : "All connected"} />
      <KeyFigure label="Phones attached" value={count(c.phones_attached)} context={c.phones_connected === null ? "With a data session" : `${count(c.phones_connected)} on the radio right now`} />
      <KeyFigure label="VoLTE registered" value={count(c.volte_registered)} context={volteGap ? <Badge tone="amber">Fewer than attached</Badge> : "Phones that can make VoLTE calls"} />
      <KeyFigure label="Calls in progress" value={count(mayReadCalls ? live.data?.calls : c.calls_active)} context="Right now" to={mayReadCalls ? "/network?tab=live" : undefined} />
    </div>
  );
}

function Enbs({ enbs, now }: { enbs: Enb[]; now: number }) {
  return (
    <section className="card card--table">
      <div className="net-head">
        <h2>eNBs</h2>
        <p className="muted">Every eNB that has had an S1 connection to the MME, and every one named in a site. Down shows when it dropped.</p>
      </div>
      <div className="table-scroll">
        <table className="data-table">
          <thead><tr><th scope="col">Site</th><th scope="col">Address</th><th scope="col">State</th><th scope="col">Since (WAT)</th></tr></thead>
          <tbody>
            {enbs.length === 0 && <tr><td colSpan={4}><EmptyState title="No eNB has reported yet.">An eNB shows here once it connects to the MME or is named in a site.</EmptyState></td></tr>}
            {enbs.map((e) => (
              <tr key={e.address} className={e.up === false ? "net-row--down" : undefined}>
                <td>{e.site ?? <span className="muted">No site set</span>}</td>
                <td className="num">{e.address}</td>
                <td><EnbBadge enb={e} /></td>
                <td className="num">{e.since === null ? <span className="muted">Not known</span> : <>{formatWATShort(e.since)} <span className="muted">({ago(now - e.since)})</span></>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

function Hosts({ v, now }: { v: NetworkView; now: number }) {
  const c = v.counters;
  const extra: Partial<Record<HostName, [string, number | null | undefined][]>> = {
    "core-cp": [["Data sessions", c.data_sessions], ["Bearers", c.bearers], ["PCRF Rx links", c.pcrf_rx_peers]],
  };
  return (
    <div className="net-hosts">
      {v.hosts.map((h) => (
        <section key={h.host} className="card">
          <div className="net-hosthead">
            <h2>{HOST_LABEL[h.host]}</h2>
            {h.stale ? <Badge tone="red">Silent</Badge> : <Badge tone="green">Reporting</Badge>}
          </div>
          <p className="muted net-hint">{h.reportedAt === null ? "Never reported." : `Last report ${ago(now - h.reportedAt)}.`}</p>
          {(extra[h.host] ?? []).map(([label, value]) => (
            <div key={label} className="net-kv">
              <span>{label}</span>
              <b className={label === "PCRF Rx links" && value === 0 ? "net-bad" : undefined}>{count(h.stale ? null : value)}</b>
            </div>
          ))}
          <ul className="net-services">
            {h.services.length === 0 && <li className="muted">No services reported.</li>}
            {h.services.map((s) => (
              <li key={s.name}><span>{s.name}</span><Badge tone={h.stale ? "grey" : serviceTone(s.state)}>{s.state}</Badge></li>
            ))}
          </ul>
        </section>
      ))}
    </div>
  );
}

function NetworkState() {
  const { data, isPending, isError, refetch } = useQuery({ queryKey: ["network"], queryFn: getNetwork, refetchInterval: 15_000 });
  const now = data?.generatedAt ?? 0; // the server's clock, so "ago" agrees with what it kept
  return (
    <>
      {isPending && <div className="card skeleton" style={{ height: 120 }} aria-busy="true" />}
      {isError && <div className="card"><ErrorNote onRetry={() => void refetch()}>The network could not be loaded.</ErrorNote></div>}
      {data && (
        <>
          <Silent hosts={data.hosts} now={now} />
          <VolteDropAlert drop={data.volteDrop} now={now} registered={data.counters.volte_registered} />
          <Figures v={data} />
          <Enbs enbs={data.enbs} now={now} />
          <Hosts v={data} now={now} />
        </>
      )}
    </>
  );
}

const TABS = [{ key: "network", label: "Network" }, { key: "calls", label: "Calls" }, { key: "live", label: "Live calls" }] as const;
const CONTEXT = {
  network: "What the core and voice VMs last reported. Refreshes every 15 seconds. Read only: changes are made on the terminal.",
  calls: "Whether calls are getting through. Refreshes every 15 seconds; a call shows a minute or two after it ends.",
  live: "Who is on a call now, and the most calls at once. Refreshes every 15 seconds; the voice VM sends its list every minute.",
};

export default function NetworkScreen() {
  const mayReadCalls = useCan()("read_calls");
  const [params, setParams] = useSearchParams();
  const tab = (mayReadCalls && TABS.find((t) => t.key === params.get("tab"))?.key) || "network"; // the open tab lives in the URL
  return (
    <div className="page">
      <PageHeader title="Network" context={CONTEXT[tab]} />
      {mayReadCalls && <Tabs label="Parts of the network" items={TABS} value={tab} onChange={(key) => setParams(key === "network" ? {} : { tab: key }, { replace: true })} />}
      {tab === "calls" ? <CallsTab /> : tab === "live" ? <LiveCallsTab /> : <NetworkState />}
    </div>
  );
}
