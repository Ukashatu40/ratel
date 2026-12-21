import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Dialog } from "../../components/Dialog";
import { newIdempotencyKey } from "../../lib/api";
import { formatNaira } from "../../lib/format";
import { getRenewal, setRenewal } from "./api";
import type { Renewal } from "./realApi";

export function RenewalControl({ lineId, canEdit }: { lineId: string; canEdit: boolean }) {
  const client = useQueryClient();
  const key = ["line", lineId, "renewal"];
  const [quote, setQuote] = useState<Renewal | null>(null);
  const status = useQuery({ queryKey: key, queryFn: () => getRenewal(lineId) });
  const save = useMutation({
    mutationFn: (choice: Renewal) => setRenewal(lineId, choice, newIdempotencyKey()),
    onSuccess: (updated) => client.setQueryData(key, updated),
    onSettled: () => {
      setQuote(null);
      void client.invalidateQueries({ queryKey: ["line", lineId] });
    },
  });
  const plan = status.data;
  if (status.isError) return (
    <div className="alert alert--warn">Auto-renewal unavailable. <button type="button" className="btn btn--sm" onClick={() => void status.refetch()}>Retry</button></div>
  );
  if (!plan) return <div className="muted" role="status">Checking auto-renewal…</div>;
  return (
    <section className="card ld-renewal" aria-label="Plan renewal">
      <div>
        <strong aria-live="polite">Auto-renewal {plan.enabled ? "on" : "off"}</strong>
        <div className="muted">{plan.name} · {formatNaira(plan.price_kobo)} · {plan.enabled
          ? "Renews when data runs out or expires, including after a top-up."
          : "One-time purchase. No automatic airtime deduction."}</div>
        {save.isError && <div role="alert">Change unconfirmed. Check the latest status before trying again.</div>}
      </div>
      {canEdit && (plan.enabled || plan.can_enable) && (
        <button type="button" className="btn btn--outline btn--sm" disabled={save.isPending}
          onClick={() => { save.reset(); setQuote(plan); }}>
          Turn {plan.enabled ? "off" : "on"} auto-renewal
        </button>
      )}
      {quote && (
        <Dialog title={quote.enabled ? "Turn off auto-renewal?" : "Turn on auto-renewal?"}
          onClose={() => { if (!save.isPending) setQuote(null); }}>
          <p>{quote.enabled
            ? "Current data stays valid until it runs out or expires. Future top-ups will stay as airtime."
            : <>Confirm the customer agreed to pay <b>{formatNaira(quote.price_kobo)}</b> from airtime for {quote.name} whenever data runs out or expires. If data has run out, this can happen immediately or after a top-up.</>}</p>
          <div className="ld-renewal-actions">
            <button type="button" className="btn btn--outline" disabled={save.isPending} onClick={() => setQuote(null)}>Cancel</button>
            <button type="button" className="btn" disabled={save.isPending} onClick={() => save.mutate(quote)}>
              {save.isPending ? "Saving…" : quote.enabled ? "Confirm turn off" : "Confirm customer consent"}
            </button>
          </div>
        </Dialog>
      )}
    </section>
  );
}
