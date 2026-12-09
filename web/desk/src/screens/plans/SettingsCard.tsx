import { useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ErrorNote } from "../../components/TableStates";
import { useToast } from "../../components/toastContext";
import { formatNaira } from "../../lib/format";
import { getSettings, saveSettings } from "./api";
import type { CatalogueSettings, SettingsView } from "./types";

// Airtime limits, call rates and the SMS price (docs/catalogue.md, ADR 0013). Typed in naira, kept in whole kobo.
interface Form { airtimeMin: string; cardMin: string; cardMax: string; presets: string; onnet: string; offnet: string; sms: string; vouchers: string; reason: string }

const naira = (kobo: number) => (kobo / 100).toFixed(2).replace(/\.00$/, "");
const toForm = (s: CatalogueSettings): Form => ({
  airtimeMin: naira(s.airtimeMinKobo), cardMin: naira(s.cardMinKobo), cardMax: naira(s.cardMaxKobo),
  presets: s.presetsKobo.map(naira).join(", "), onnet: naira(s.onnetKoboPerMin), offnet: naira(s.offnetKoboPerMin), sms: naira(s.smsOnnetKobo), vouchers: s.voucherValuesKobo.map(naira).join(", "), reason: "",
});
const kobo = (text: string): number | null => (/^\d+(\.\d{1,2})?$/.test(text.trim()) ? Math.round(Number(text) * 100) : null);

function build(f: Form, gateway: { minKobo: number; maxKobo: number }): { value: CatalogueSettings | null; error: string } {
  const airtimeMinKobo = kobo(f.airtimeMin), cardMinKobo = kobo(f.cardMin), cardMaxKobo = kobo(f.cardMax);
  const onnet = kobo(f.onnet), offnet = kobo(f.offnet), sms = kobo(f.sms);
  const presets = f.presets.split(",").map((p) => p.trim()).filter(Boolean).map(kobo);
  const vouchers = f.vouchers.split(",").map((p) => p.trim()).filter(Boolean).map(kobo);
  if ([airtimeMinKobo, cardMinKobo, cardMaxKobo, onnet, offnet, sms].some((v) => v === null) || presets.some((p) => p === null) || vouchers.some((v) => v === null)) {
    return { value: null, error: "Enter amounts in naira, for example 20 or 2.50." };
  }
  const list = presets as number[];
  if ((airtimeMinKobo as number) < 1) return { value: null, error: "The smallest top-up must be more than zero." };
  if ((cardMinKobo as number) < gateway.minKobo) return { value: null, error: `The payment gateway takes no less than ${formatNaira(gateway.minKobo)} by card.` };
  if ((cardMaxKobo as number) > gateway.maxKobo) return { value: null, error: `The payment gateway takes no more than ${formatNaira(gateway.maxKobo)} by card.` };
  if ((cardMinKobo as number) < (airtimeMinKobo as number) || (cardMaxKobo as number) < (cardMinKobo as number)) return { value: null, error: "Check the order: smallest top-up, then card minimum, then card maximum." };
  if (list.length < 1 || list.length > 6) return { value: null, error: "Give between 1 and 6 airtime amounts for the menus." };
  if (list.some((p, i) => i > 0 && p <= list[i - 1])) return { value: null, error: "Airtime amounts must be different and smallest first." };
  if (list[0] < (cardMinKobo as number) || list[list.length - 1] > (cardMaxKobo as number)) return { value: null, error: "Every airtime amount must be within the card limits." };
  const values = vouchers as number[];
  if (values.length < 1 || values.length > 8) return { value: null, error: "Give between 1 and 8 voucher values." };
  if (values.some((v, i) => i > 0 && v <= values[i - 1])) return { value: null, error: "Voucher values must be different and smallest first." };
  if (values[0] < (airtimeMinKobo as number) || values[values.length - 1] > (cardMaxKobo as number)) return { value: null, error: "Every voucher value must be between the smallest top-up and the card maximum." };
  if (!f.reason.trim()) return { value: null, error: "Say why, for example: launch rates." };
  return {
    value: { airtimeMinKobo: airtimeMinKobo as number, cardMinKobo: cardMinKobo as number, cardMaxKobo: cardMaxKobo as number, presetsKobo: list, onnetKoboPerMin: onnet as number, offnetKoboPerMin: offnet as number, smsOnnetKobo: sms as number, voucherValuesKobo: values },
    error: "",
  };
}

// `editable` is false for a role without manage_catalogue (ADR 0014): the values show, nothing can be changed.
export function SettingsCard({ editable = true }: { editable?: boolean }) {
  const view = useQuery({ queryKey: ["catalogue-settings"], queryFn: getSettings });
  if (view.isError) return <section className="card"><ErrorNote onRetry={() => void view.refetch()}>The settings could not be loaded.</ErrorNote></section>;
  if (!view.data) return <section className="card skeleton" style={{ height: 320 }} aria-busy="true" />;
  return <SettingsForm view={view.data} editable={editable} />;
}

function SettingsForm({ view, editable }: { view: SettingsView; editable: boolean }) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [form, setForm] = useState<Form>(() => toForm(view.settings));
  const [error, setError] = useState("");
  const [saved, setSaved] = useState(false);
  const save = useMutation({
    mutationFn: ({ value, reason }: { value: CatalogueSettings; reason: string }) => saveSettings(value, reason),
    onSuccess: () => { toast("Airtime, call and text settings saved"); setSaved(true); setForm((f) => ({ ...f, reason: "" })); void queryClient.invalidateQueries({ queryKey: ["catalogue-settings"] }); },
  });

  const gateway = view.gateway;
  const stored = toForm(view.settings);
  const changed = (Object.keys(stored) as (keyof Form)[]).some((k) => k !== "reason" && form[k].trim() !== stored[k]);
  const input = (k: keyof Form, label: string, hint?: string) => (
    <div className="field">
      <label htmlFor={`s-${k}`}>{label}</label>
      <input id={`s-${k}`} className="input" value={form[k]} readOnly={!editable} aria-describedby={hint ? `s-${k}-hint` : undefined} onChange={(e) => { setSaved(false); setForm({ ...form, [k]: e.target.value }); }} inputMode={k === "presets" || k === "vouchers" || k === "reason" ? "text" : "decimal"} />
      {hint && <span id={`s-${k}-hint`} className="field__hint">{hint}</span>}
    </div>
  );
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (!editable || save.isPending || !changed || !form.reason.trim()) return; // Enter does nothing until there is something to save
    const { value, error: found } = build(form, gateway);
    setError(found);
    if (value) save.mutate({ value, reason: form.reason.trim() });
  };

  return (
    <section className="card">
      <h2>Airtime, calls and texts <span className="muted plans__hint">amounts in naira</span></h2>
      <form style={{ marginTop: 12 }} onSubmit={submit} noValidate>
      <div className="plans-form">
        {input("airtimeMin", "Smallest top-up (₦)", "Where no payment processor sets a floor")}
        {input("cardMin", "Card payment minimum (₦)", `Gateway floor ${formatNaira(gateway.minKobo)}`)}
        {input("cardMax", "Card payment maximum (₦)")}
        {input("presets", "Airtime amounts in the SMS and USSD menus (₦)", "Comma separated, smallest first, up to 6")}
        {input("onnet", "Calls to Ratelplus numbers (₦ per minute)", "Charged per second")}
        {input("offnet", "Calls to other networks (₦ per minute)", "Charged per second")}
        {input("sms", "Texts to Ratelplus numbers (₦ each)", "Texts to 555 are free; texts to other networks are not sent")}
        {input("vouchers", "Voucher face values (₦)", "Comma separated, smallest first, up to 8: the values a voucher batch can have")}
        {editable && input("reason", "Why the settings change (kept in the audit trail)")}
      </div>
      {(error || save.isError) && <div className="alert alert--danger" role="alert" style={{ margin: "8px 0" }}>{error || save.error?.message}</div>}
      {saved && !save.isPending && <div className="alert alert--ok" style={{ margin: "8px 0" }}>Saved. New calls, texts and top-ups use these values.</div>}
      {editable && (
        <div className="plans-actions">
          <button type="submit" className="btn" disabled={save.isPending || !changed || !form.reason.trim()}>{save.isPending ? "Saving..." : "Save airtime, call & text settings"}</button>
          {!changed ? <span className="muted">Nothing is changed yet.</span> : !form.reason.trim() ? <span className="muted">Say why the settings change to save them.</span> : null}
        </div>
      )}
      </form>
    </section>
  );
}
