import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Badge, type Tone } from "../../components/ui";
import { BarChart, RingChart } from "../../components/charts/charts";
import { newIdempotencyKey } from "../../lib/api";
import { formatBytesAuto, formatWAT, weekdayShort } from "../../lib/format";
import { useCan } from "../../lib/permissions";
import { InterconnectControl } from "./InterconnectControl";
import { getNetwork, setRouterMode } from "./api";
import type { LineDetail, NetworkCheck, NetworkDifference } from "./types";

const STATUS: Record<NetworkCheck["status"], [Tone, string]> = {
  active: ["green", "In service"], provisioned: ["amber", "Not in service"], barred: ["red", "Barred"], unknown: ["grey", "Not known to RatelLink"],
};
const DIFFERENCE: Record<NetworkDifference, string> = {
  not_in_service: "RatelLink gives the line no service, but its state says it should have it.",
  in_service: "RatelLink still gives the line service, but its state says it should have none.",
  number: "RatelLink has another number for this SIM.",
  no_calls: "No ims APN: the line cannot make or receive calls.",
  internet_on: "The internet is on, but the line's state says it should be off.",
  internet_off: "The internet is off, but the line's state says it should be on.",
  speeds: "The internet speeds are not the ones the line's state calls for.",
};

// The ring and its two lines of text, from RatelBSS's allowance buckets.
function allowanceView(line: LineDetail): { fraction: number; label: string; sub: string; text: string; validity: string } {
  if (line.state === "awaiting_activation") return { fraction: 0, label: "–", sub: "not started", text: line.planName, validity: "Not started" };
  if (line.pendingWelcomeBytes && (line.state === "active" || line.state === "expired") && !line.allowanceTotalBytes) return {
    fraction: 0, label: "–", sub: "waiting", text: `${formatBytesAuto(line.pendingWelcomeBytes)} welcome data`,
    validity: "7 days from the first successful network connection",
  };
  const total = line.allowanceTotalBytes;
  if (total > 0) {
    const fraction = line.allowanceUsedBytes / total;
    return {
      fraction, label: `${Math.round(fraction * 100)}%`, sub: "used",
      text: `${formatBytesAuto(line.allowanceUsedBytes)} of ${formatBytesAuto(total)} used`,
      validity: line.planEndsEpoch ? `Valid until ${formatWAT(line.planEndsEpoch)}` : "",
    };
  }
  // Nothing valid now: the plan ended (expired), or the line never had an allowance.
  return {
    fraction: 0, label: "–", sub: "no allowance", text: "No data allowance",
    validity: line.allowanceEndedEpoch ? `Ended ${formatWAT(line.allowanceEndedEpoch)}` : "No plan bought yet",
  };
}

// The data APN is "ratelplus.net" (ADR 0017); RatelLink may still report the old name "internet" during the rename.
const DATA_APNS = ["ratelplus.net", "internet"];
const internetText = (n: NetworkCheck): string =>
  n.status !== "active" ? "None" : !n.apns.some((a) => DATA_APNS.includes(a)) ? "Off" : n.speedUlMbps !== null && n.speedDlMbps !== null ? `Provisioned, ${n.speedUlMbps} up / ${n.speedDlMbps} down Mbps` : "Provisioned";

function NetworkRows({ lineKey, state }: { lineKey: string; state: LineDetail["state"] }) {
  // Its own query: RatelLink not answering leaves the rest of the page working. Under ["line", key], so a care action refreshes it.
  const { data, isPending, isError, refetch, isFetching } = useQuery({
    queryKey: ["line", lineKey, "network"],
    queryFn: () => getNetwork(lineKey),
    retry: false,
    staleTime: 30_000,
  });
  if (isPending) {
    return (
      <>
        <div className="ld-kv"><span>Static IP address</span><span className="muted">Checking…</span></div>
        <div className="ld-kv"><span>Provisioning</span><Badge tone="grey">Checking…</Badge></div>
        <div className="ld-kv"><span>Network check</span><Badge tone="grey">Checking…</Badge></div>
      </>
    );
  }
  if (isError) {
    return (
      <>
        <div className="ld-kv"><span>Static IP address</span><span className="muted">Not known</span></div>
        <div className="ld-kv"><span>Provisioning</span><Badge tone="grey">Not known</Badge></div>
        <div className="ld-kv">
          <span>Network check</span>
          <span>
            <Badge tone="grey">Not checked: RatelLink did not answer</Badge>{" "}
            <button type="button" className="btn btn--sm btn--outline" disabled={isFetching} onClick={() => refetch()}>Try again</button>
          </span>
        </div>
      </>
    );
  }
  const [sTone, sText] = STATUS[data.status];
  return (
    <>
      <div className="ld-kv"><span>Data APN</span><span>{internetText(data)}</span></div>
      {state === "expired" && <div className="ld-kv"><span>Internet policy</span><span>Restricted until a data plan starts</span></div>}
      <div className="ld-kv"><span>Static IP address</span><span>{data.ueIp ?? "Not assigned"}</span></div>
      <div className="ld-kv"><span>Provisioning</span><Badge tone={sTone}>{sText}</Badge></div>
      <div className="ld-kv"><span>Network check</span><Badge tone={data.matches ? "green" : "red"}>{data.matches ? "Matches RatelLink" : "Does not match"}</Badge></div>
      {!data.matches && (
        <ul className="ld-diffs" aria-label="Differences from RatelLink">
          {data.differences.map((d) => <li key={d}>{DIFFERENCE[d]}</li>)}
        </ul>
      )}
      <div className="muted" style={{ fontSize: 12, marginTop: 6 }}>Checked {formatWAT(data.checkedAt)}. RatelLink shows what it last wrote; the phone gets it at its next attach.</div>
    </>
  );
}

// What the SIM is in: a phone, or a desk phone with WiFi (router mode, ADR 0019). Staff who can sell lines can
// switch it, to fix a wrong choice at the counter. The phone picks it up when it is powered off and on.
function DeviceRow({ line, lineKey }: { line: LineDetail; lineKey: string }) {
  const can = useCan();
  const queryClient = useQueryClient();
  const [confirming, setConfirming] = useState(false);
  const change = useMutation({
    mutationFn: () => setRouterMode(lineKey, !line.routerDevice, newIdempotencyKey()),
    onSuccess: () => {
      setConfirming(false);
      void queryClient.invalidateQueries({ queryKey: ["line", line.lineId] });
      void queryClient.invalidateQueries({ queryKey: ["line"] });
    },
  });
  const allowed = can("create_line") && line.state !== "terminated";
  const to = line.routerDevice ? "a phone" : "a desk phone with WiFi";
  return (
    <>
      <div className="ld-kv">
        <span>Device</span>
        <span>
          {line.routerDevice ? "Desk phone with WiFi" : "Phone"}
          {allowed && !confirming && (
            <button type="button" className="btn btn--outline btn--sm" style={{ marginLeft: 8 }} onClick={() => setConfirming(true)}>Change</button>
          )}
        </span>
      </div>
      {confirming && (
        <div className="ld-info" role="group" aria-label="Change device">
          <p>
            Make this line {to}?{" "}
            {line.routerDevice
              ? "Only do this if the SIM is in a phone or tablet: a desk phone's WiFi will lose the internet."
              : "Only do this if the SIM is in a desk phone with WiFi: a phone on this line gets no internet."}{" "}
            Then power the device off and on.
          </p>
          <div className="sell-actions">
            <button type="button" className="btn" disabled={change.isPending} onClick={() => change.mutate()}>
              {change.isPending ? "Changing..." : `Make it ${to}`}
            </button>
            <button type="button" className="btn btn--outline" disabled={change.isPending} onClick={() => { setConfirming(false); change.reset(); }}>Cancel</button>
          </div>
          {change.isError && <div className="alert alert--danger" role="alert">Not changed: {change.error.message}</div>}
        </div>
      )}
    </>
  );
}

export function OverviewTab({ line, lineKey }: { line: LineDetail; lineKey: string }) {
  const allowance = allowanceView(line);
  const used = allowance.fraction >= 1;
  const [now] = useState(() => Math.floor(Date.now() / 1000)); // when the page opened: tells a bucket still to come
  return (
    <>
      {line.state === "out_of_data" && (
        <div className="ld-info">The data allowance is used up, so the internet is slowed or off. Calls still work. Buying a bundle or a new plan returns the line to active.</div>
      )}
      {!!line.pendingWelcomeBytes && (line.state === "active" || line.state === "expired") && (
        <div className="ld-info">{formatBytesAuto(line.pendingWelcomeBytes)} of welcome data is reserved. Its seven days start when the SIM next connects to Ratelplus. SIM status shows provisioning, not live coverage.</div>
      )}
      {line.state === "expired" && !line.pendingWelcomeBytes && (
        <div className="ld-info">The plan has ended. The SIM stays active for calls, SMS and 555. A new data plan restores internet access. SIM status does not confirm live coverage.</div>
      )}
      <InterconnectControl key={lineKey} lineKey={lineKey} line={line} />
      <div className="ld-grid">
        <section className="card ld-ring">
          <div className="muted ld-left">Data allowance</div>
          <RingChart fraction={allowance.fraction} label={allowance.label} sub={allowance.sub} color={used ? "#e4002b" : "#00338d"} />
          <b>{allowance.text}</b>
          {allowance.validity && <div className="muted">{allowance.validity}</div>}
          {line.buckets.length > 1 && (
            <div className="ld-buckets" aria-label="Allowance buckets">
              {line.buckets.map((b) => (
                <div key={b.bucketId}>
                  <span>{b.name ?? (b.kind === "plan" ? "Plan" : "Bundle")}: {formatBytesAuto(b.totalBytes - b.usedBytes)} left</span>
                  <span>{b.validFrom > now ? `from ${formatWAT(b.validFrom)}` : `to ${formatWAT(b.validTo)}`}</span>
                </div>
              ))}
            </div>
          )}
        </section>
        <section className="card">
          <h2>Data used per day (GB)</h2>
          <BarChart label={`Data used per day: ${line.dailyUsage.map((d) => `${weekdayShort(d.date)} ${Math.round(d.bytes / 1e7) / 100} GB`).join(", ")}`} values={line.dailyUsage.map((d) => Math.round(d.bytes / 1e7) / 100)} labels={line.dailyUsage.map((d) => weekdayShort(d.date))} />
        </section>
        <section className="card">
          <h2>Line profile</h2>
          <DeviceRow line={line} lineKey={lineKey} />
          <div className="ld-kv"><span>Speed profile (plan)</span><span>{line.speedUlMbps} up / {line.speedDlMbps} down Mbps</span></div>
          <NetworkRows lineKey={lineKey} state={line.state} />
        </section>
      </div>
    </>
  );
}
