import { useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ErrorNote } from "../../components/TableStates";
import { useToast } from "../../components/toastContext";
import { formatNaira, formatWAT } from "../../lib/format";
import { afterVAT, callPrice, loadVoice, parseRate, pending, saveVoice, toWATSeconds, type Action, type Change, type Overview, type Revision } from "./voice";
import "./VoiceTariffs.css";

const key = ["voice-tariffs"];
const labels = { draft: "Draft", approve: "Approved", withdraw: "Withdrawn" };
const naira = (rate: number) => String(rate / 100);
const perSecond = (rate: number) => (rate % 60 ? "≈ " : "") + Number((rate / 60).toFixed(4)) + " kobo/s";

function Current({ data }: { data: Overview }) {
  const start = data.charging_from;
  const charging = start !== null && start <= data.server_time;
  return <section className="card vt-current">
    <div className="vt-row">
      <h2>Current voice rates</h2>
      <span className={"badge " + (charging ? "badge--green" : "badge--grey")}>
        {charging ? "Charging on" : start === null ? "Charging off" : "Charging starts " + formatWAT(start)}
      </span>
    </div>
    <div className="vt-rates">
      {([["Ratel to Ratel", data.onnet], ["Other Nigerian networks", data.offnet]] as const).map(([name, rate]) =>
        <div key={name}><span>{name}</span><div><strong>{formatNaira(rate)}</strong> / min</div><span className="muted num">{perSecond(rate)}</span></div>)}
      <div><b>Per-second billing</b><p>Answered time only · {data.vat_bps / 100}% VAT included</p>
        <p className="muted">{data.active?.effective_at ? "Effective " + formatWAT(data.active.effective_at) : "Existing catalogue rates"}</p></div>
    </div>
    {!charging && <p className="vt-info">Changing prices here cannot turn on airtime deductions.</p>}
  </section>;
}

function Preview({ onnet, offnet, vat }: { onnet: number | null; offnet: number | null; vat: number }) {
  const [carrier, setCarrier] = useState("");
  const quote = parseRate(carrier);
  const price = (rate: number | null, seconds: number) => rate === null ? "—" : formatNaira(callPrice(rate, seconds));
  return <section className="card vt-preview">
    <h2>Call cost preview</h2>
    <table className="data-table">
      <thead><tr><th scope="col">Answered</th><th scope="col" className="right">On-net</th><th scope="col" className="right">Off-net</th></tr></thead>
      <tbody>{[1, 10, 30, 60, 90].map((seconds) => <tr key={seconds}><td>{seconds} s</td>
        <td className="right num">{price(onnet, seconds)}</td><td className="right num">{price(offnet, seconds)}</td></tr>)}</tbody>
    </table>
    <p className="muted">Each call total rounds up to the next whole kobo when needed. Unanswered calls cost ₦0.</p>
    <div className="field"><label htmlFor="vt-carrier">Carrier cost per minute (₦, optional)</label>
      <input className="input" id="vt-carrier" inputMode="decimal" placeholder="Enter a quote to estimate margin" value={carrier} onChange={e => setCarrier(e.target.value)} />
      <span className="field__hint" aria-live="polite">{carrier && !quote ? "Enter a positive amount with up to two decimal places." :
        quote && offnet ? formatNaira(afterVAT(offnet, vat) - quote) + " per off-net minute after VAT and carrier cost, before other expenses." :
          "For comparison only. This quote stays in your browser."}</span>
    </div>
  </section>;
}

function Editor({ data }: { data: Overview }) {
  const client = useQueryClient();
  const toast = useToast();
  const proposal = pending(data);
  const scheduled = proposal?.action === "approve";
  const initial = proposal ?? data;
  const [mode, setMode] = useState<Action>("draft");
  const [on, setOn] = useState(naira(initial.onnet));
  const [off, setOff] = useState(naira(initial.offnet));
  const [reference, setReference] = useState("");
  const [reason, setReason] = useState("");
  const [when, setWhen] = useState("");
  const [confirmed, setConfirmed] = useState(false);
  const [error, setError] = useState("");
  const onnet = parseRate(on), offnet = parseRate(off);
  const changed = onnet !== initial.onnet || offnet !== initial.offnet;
  const locked = scheduled || mode !== "draft";
  const save = useMutation({
    mutationFn: saveVoice,
    onSuccess: (updated, input) => {
      client.setQueryData(key, updated);
      void client.invalidateQueries({ queryKey: ["catalogue-settings"] });
      toast(input.action === "draft" ? "Voice draft saved" : input.action === "withdraw" ? "Pending change withdrawn" : pending(updated) ? "Voice rates scheduled" : "Voice rates updated");
    },
  });
  const switchTo = (next: Action) => {
    setMode(next); setError(""); setReason(""); setConfirmed(false); setReference(""); setWhen(""); save.reset();
  };
  function submit(e: FormEvent) {
    e.preventDefault();
    if (save.isPending || (scheduled && mode !== "withdraw")) return;
    const change: Change = { revision: data.history[0]?.revision ?? 0, action: mode, reason: reason.trim() };
    if (mode === "draft") {
      if (onnet === null || offnet === null) return setError("Enter two positive naira amounts with up to two decimal places.");
      if (!changed) return setError("Change a rate before saving.");
      change.onnet = onnet; change.offnet = offnet;
    } else if (mode === "approve") {
      if (!confirmed || !reference.trim() || !proposal || changed) return setError("Confirm written approval for the saved rates.");
      change.approval_ref = reference.trim();
      if (when) {
        const at = toWATSeconds(when);
        if (!Number.isInteger(at) || at <= data.server_time) return setError("Choose a future start in West Africa Time.");
        change.effective_at = at;
      }
    }
    if (!change.reason) return setError("Give a reason for the audit trail.");
    setError(""); save.mutate(change);
  }
  return <div className="vt-grid">
    <section className="card vt-editor">
      <div className="vt-row"><h2>{mode === "withdraw" ? "Withdraw change" : mode === "approve" ? "Review approval" : scheduled ? "Scheduled rates" : proposal ? "Edit draft" : "Propose new rates"}</h2>
        {proposal && <span className="badge badge--blue">{scheduled ? "Scheduled" : "Draft"}</span>}</div>
      <p className="muted">{scheduled && proposal?.effective_at ? "Starts " + formatWAT(proposal.effective_at) : "Enter prices per minute including VAT. Drafts never affect calls."}</p>
      <form onSubmit={submit} noValidate>
        <fieldset disabled={save.isPending}>
          <div className="vt-inputs">
            <div className="field"><label htmlFor="vt-on">On-net (₦/min)</label>
              <input className="input" id="vt-on" inputMode="decimal" value={on} readOnly={locked} onChange={e => setOn(e.target.value)} />
              {onnet && <span className="field__hint">{perSecond(onnet)}</span>}</div>
            <div className="field"><label htmlFor="vt-off">Off-net (₦/min)</label>
              <input className="input" id="vt-off" inputMode="decimal" value={off} readOnly={locked} onChange={e => setOff(e.target.value)} />
              {offnet && <span className="field__hint">{perSecond(offnet)}</span>}</div>
          </div>
          {mode === "approve" && <>
            <div className="field"><label htmlFor="vt-ref">NCC approval reference</label>
              <input id="vt-ref" className="input" maxLength={120} value={reference} onChange={e => setReference(e.target.value)} />
              <span className="field__hint">Use the written tariff approval. Keep the document in the compliance register.</span></div>
            <div className="field"><label htmlFor="vt-at">Effective date and time (WAT)</label>
              <input className="input" id="vt-at" type="datetime-local" value={when} onChange={e => setWhen(e.target.value)} />
              <span className="field__hint">Leave blank to apply immediately to new calls.</span></div>
            <label className="vt-confirm"><input type="checkbox" checked={confirmed} onChange={e => setConfirmed(e.target.checked)} /> I verified written approval for both prices and the start time.</label>
          </>}
          {(!scheduled || mode === "withdraw") && <div className="field"><label htmlFor="vt-reason">Reason for change</label>
            <input className="input" id="vt-reason" value={reason} maxLength={200} placeholder="Recorded in the audit trail" onChange={e => setReason(e.target.value)} /></div>}
          {mode === "withdraw" && <p>The current rates will stay in place. The audit history will be preserved.</p>}
          {(error || save.isError) && <div className="alert alert--danger" role="alert">{error || save.error?.message} <button className="link" type="button" onClick={() => void client.invalidateQueries({ queryKey: key })}>Refresh rates</button></div>}
          <div className="plans-actions">
            {(!scheduled || mode === "withdraw") && <button type="submit" className="btn" disabled={mode === "approve" && (!confirmed || !reference.trim())}>
              {save.isPending ? "Saving…" : mode === "draft" ? "Save draft" : mode === "withdraw" ? "Confirm withdrawal" : when ? "Schedule rates" : "Apply rates now"}
            </button>}
            {mode === "draft" && proposal && !scheduled && <button type="button" className="btn btn--outline" disabled={changed} onClick={() => switchTo("approve")}>Review approval</button>}
            {mode === "draft" && proposal && <button type="button" className="link" disabled={changed} onClick={() => switchTo("withdraw")}>Withdraw</button>}
            {mode !== "draft" && <button type="button" className="link" onClick={() => switchTo("draft")}>Cancel</button>}
          </div>
        </fieldset>
      </form>
    </section>
    <Preview onnet={onnet} offnet={offnet} vat={data.vat_bps} />
  </div>;
}

function History({ rows }: { rows: Revision[] }) {
  return <section className="card card--table"><h2 className="plans__h">Tariff history</h2>
    {!rows.length ? <p className="muted vt-empty">No tariff changes recorded yet.</p> :
      <div className="table-scroll"><table className="data-table">
        <thead><tr>{["Change", "On-net / min", "Off-net / min", "Effective", "Staff and reason"].map(title => <th scope="col" key={title}>{title}</th>)}</tr></thead>
        <tbody>{rows.map(r => <tr key={r.revision}>
          <td><b>#{r.revision} · {labels[r.action]}</b><small>{formatWAT(r.recorded_at)}</small></td>
          <td className="num">{formatNaira(r.onnet)}</td><td className="num">{formatNaira(r.offnet)}</td>
          <td>{r.effective_at ? formatWAT(r.effective_at) : "—"}<small>{r.approval_ref}</small></td>
          <td>{r.actor}<small>{r.reason}</small></td>
        </tr>)}</tbody>
      </table></div>}
  </section>;
}

export function VoiceTariffs({ editable }: { editable: boolean }) {
  const query = useQuery({ queryKey: key, queryFn: loadVoice, refetchInterval: 30000 });
  const data = query.data;
  if (query.isError) return <section className="card"><ErrorNote onRetry={() => void query.refetch()}>Could not load voice tariffs.</ErrorNote></section>;
  if (!data) return <section className="card skeleton" style={{ height: 280 }} aria-busy="true" />;
  return <div className="vt">
    <Current data={data} />
    {editable && <Editor key={String(data.history[0]?.revision ?? 0) + "-" + String(data.active?.revision ?? 0)} data={data} />}
    <History rows={data.history} />
  </div>;
}
