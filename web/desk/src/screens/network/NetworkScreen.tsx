import { useQuery } from "@tanstack/react-query";
import { Badge, type Tone } from "../../components/ui";
import { formatAgo as ago, formatCount, formatWAT } from "../../lib/format";
import { KpiCard } from "../dashboard/KpiCard";
import { getNetwork } from "./api";
import type { Enb, HostName, HostReport, NetworkView } from "./types";
import "./NetworkScreen.css";

// The Network page (ADR 0014): read only. It shows what core-cp, core-up and the voice VM last reported, every 15 seconds.
// Nothing here changes the network; restarts and fixes stay on the terminal, with backups.

const HOST_LABEL: Record<HostName, string> = { "core-cp": "core-cp (MME, SMF, HSS, PCRF)", "core-up": "core-up (UPF)", voice: "Voice VM (IMS, SMS)" };
const GOOD = new Set(["active", "running"]);
const BAD = new Set(["failed", "inactive", "exited", "dead", "unknown"]);

const count = (n: number | null | undefined) => (n === null || n === undefined ? "—" : formatCount(n));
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

function Kpis({ v }: { v: NetworkView }) {
  const c = v.counters;
  const known = v.enbs.filter((e) => e.up !== null);
  const up = v.enbs.filter((e) => e.up === true).length;
  const down = known.length - up;
  const volteGap = c.volte_registered !== null && c.phones_attached !== null && c.volte_registered < c.phones_attached;
  const unknown = <Badge tone="grey">Unknown</Badge>;
  return (
    <div className="dash__kpis">
      <KpiCard label="eNBs up" value={`${up} of ${v.enbs.length}`} icon="network" tone={down > 0 ? "red" : "green"}
        badge={down > 0 ? <Badge tone="red">{down} down</Badge> : <Badge tone="green">All connected</Badge>} />
      <KpiCard label="Phones attached" value={count(c.phones_attached)} icon="sim" tone="navy"
        badge={c.phones_attached === null ? unknown : <Badge tone="blue">Data session</Badge>} delta={c.phones_connected === null ? undefined : `${count(c.phones_connected)} on the radio right now`} />
      <KpiCard label="VoLTE registered" value={count(c.volte_registered)} icon="customers" tone={volteGap ? "amber" : "green"}
        badge={c.volte_registered === null ? unknown : volteGap ? <Badge tone="amber">Fewer than attached</Badge> : <Badge tone="green">IMS</Badge>}
        delta={volteGap ? "Some attached phones cannot make VoLTE calls" : undefined} />
      <KpiCard label="Calls in progress" value={count(c.calls_active)} icon="lines" tone="navy" badge={c.calls_active === null ? unknown : <Badge tone="blue">Now</Badge>} />
    </div>
  );
}

function Enbs({ enbs, now }: { enbs: Enb[]; now: number }) {
  return (
    <section className="card net-card">
      <h3>eNBs</h3>
      <p className="muted net-hint">Every eNB that has had an S1 connection to the MME, and every one named in a site. Down shows when it dropped.</p>
      <div style={{ overflowX: "auto" }}>
        <table className="data-table">
          <thead><tr><th>Site</th><th>Address</th><th>State</th><th>Since</th></tr></thead>
          <tbody>
            {enbs.length === 0 && <tr><td colSpan={4} className="muted">No eNB has reported yet.</td></tr>}
            {enbs.map((e) => (
              <tr key={e.address} className={e.up === false ? "net-row--down" : undefined}>
                <td>{e.site ?? <span className="muted">No site set</span>}</td>
                <td className="net-mono">{e.address}</td>
                <td><EnbBadge enb={e} /></td>
                <td>{e.since === null ? <span className="muted">—</span> : <>{formatWAT(e.since)} <span className="muted">({ago(now - e.since)})</span></>}</td>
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
        <section key={h.host} className="card net-card">
          <div className="net-hosthead">
            <h3>{HOST_LABEL[h.host]}</h3>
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
              <li key={s.name}><span className="net-mono">{s.name}</span><Badge tone={h.stale ? "grey" : serviceTone(s.state)}>{s.state}</Badge></li>
            ))}
          </ul>
        </section>
      ))}
    </div>
  );
}

export default function NetworkScreen() {
  const { data, isPending, isError, refetch } = useQuery({ queryKey: ["network"], queryFn: getNetwork, refetchInterval: 15_000 });
  const now = data?.generatedAt ?? 0; // the server's clock, so "ago" agrees with what it kept
  return (
    <div className="dash">
      <div className="dash__title">
        <div>
          <h1>Network</h1>
          <p className="muted">What the core and voice VMs last reported. Refreshes every 15 seconds. Read only: changes are made on the terminal.</p>
        </div>
      </div>
      {isPending && <div className="card skeleton" style={{ height: 120 }} aria-busy="true" />}
      {isError && <div className="card dash__error">Could not load the network. <button type="button" className="btn btn--sm" onClick={() => refetch()}>Try again</button></div>}
      {data && (
        <>
          <Silent hosts={data.hosts} now={now} />
          <Kpis v={data} />
          <Enbs enbs={data.enbs} now={now} />
          <Hosts v={data} now={now} />
        </>
      )}
    </div>
  );
}
