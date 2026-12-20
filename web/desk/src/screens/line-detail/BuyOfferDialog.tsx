import { useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Dialog } from "../../components/Dialog";
import { ErrorNote } from "../../components/TableStates";
import { useToast } from "../../components/toastContext";
import { keyFor, type KeySlot } from "../../lib/api";
import { formatGB, formatMsisdn, formatNaira } from "../../lib/format";
import { getBundles } from "../plans/api";
import { buyOffer, getPlan, getWallet, isMock, type OfferToBuy } from "../sell-sim/api";
import { mockTopUp } from "../sell-sim/mock";
import type { LineDetail } from "./types";

interface Choice extends OfferToBuy { name: string; dataBytes: number }

// Renew the line's plan, or add a bundle, paid from the line's wallet (POST /v1/lines/{id}/purchases, the operation the
// first sale uses). The dialog shows the sum before it is taken: balance, price with VAT, balance after. Nothing is
// shown as bought until the API says so, and a retry of the same purchase reuses its key, so it cannot be charged twice.
export function BuyOfferDialog({ kind, line, onClose }: { kind: "plan" | "bundle"; line: LineDetail; onClose: () => void }) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const slot = useRef<KeySlot>({ signature: null, key: null });
  const [bundleId, setBundleId] = useState<string | null>(null);

  const wallet = useQuery({ queryKey: ["wallet", line.lineId], queryFn: () => getWallet(line.lineId) });
  const plan = useQuery({ queryKey: ["plan", line.planId], queryFn: () => getPlan(line.planId), enabled: kind === "plan" });
  const bundles = useQuery({ queryKey: ["bundles"], queryFn: getBundles, enabled: kind === "bundle" });
  const onSale = bundles.data?.filter((b) => b.status === "on_sale") ?? [];

  const picked = onSale.find((b) => b.bundleId === bundleId);
  const offer: Choice | null = kind === "plan"
    ? (plan.data ? { kind: "plan", id: plan.data.planId, name: plan.data.name, priceKobo: plan.data.priceKobo, validityDays: plan.data.validityDays, dataBytes: plan.data.dataBytes } : null)
    : (picked ? { kind: "bundle", id: picked.bundleId, name: picked.name, priceKobo: picked.priceKobo, validityDays: picked.validityDays, dataBytes: picked.dataBytes } : null);

  const buy = useMutation({
    mutationFn: (o: Choice) => buyOffer(line.lineId, o, keyFor(slot.current, `${o.kind}:${o.id}`)),
    onSuccess: (_, o) => {
      void queryClient.invalidateQueries({ queryKey: ["line", String(line.lineId)] });
      void queryClient.invalidateQueries({ queryKey: ["wallet"] });
      void queryClient.invalidateQueries({ queryKey: ["ledger"] });
      void queryClient.invalidateQueries({ queryKey: ["lines"] });
      void queryClient.invalidateQueries({ queryKey: ["dashboard"] });
      toast(`${o.name} bought for ${formatMsisdn(line.msisdn)}`);
      onClose();
    },
  });

  const balance = wallet.data?.balanceKobo ?? null;
  const shortfall = offer && balance !== null ? Math.max(0, offer.priceKobo - balance) : null;
  const number = formatMsisdn(line.msisdn);
  const loading = kind === "plan" ? plan.isPending : bundles.isPending;
  const failed = kind === "plan" ? plan.isError || (plan.isSuccess && !plan.data) : bundles.isError;

  return (
    <Dialog wide title={kind === "plan" ? `Renew the plan for ${number}?` : `Buy a bundle for ${number}`} onClose={onClose}>
      <p className="muted" style={{ margin: "4px 0 12px" }}>
        {kind === "plan" ? `${line.customerName} gets a new period of ${line.planName}.` : `${line.customerName} gets extra data on top of ${line.planName}.`} The price comes out of the line’s airtime balance.
      </p>

      {loading && <div className="skeleton" style={{ height: 96, borderRadius: 6 }} aria-busy="true" />}
      {failed && <ErrorNote onRetry={() => void (kind === "plan" ? plan.refetch() : bundles.refetch())}>{kind === "plan" ? "The plan could not be loaded." : "The bundles could not be loaded."}</ErrorNote>}

      {kind === "bundle" && bundles.isSuccess && (onSale.length === 0 ? <p className="alert alert--warn">No bundle is on sale.</p> : (
        <fieldset className="choice-list">
          <legend>Bundle</legend>
          {onSale.map((b) => (
            <label key={b.bundleId} className="choice">
              <input type="radio" name="bundle" value={b.bundleId} checked={bundleId === b.bundleId} onChange={() => setBundleId(b.bundleId)} />
              <span className="choice__name">{b.name}<small className="muted">{formatGB(b.dataBytes)}, {b.validityDays} {b.validityDays === 1 ? "day" : "days"}</small></span>
              <span className="num">{formatNaira(b.priceKobo)}</span>
            </label>
          ))}
        </fieldset>
      ))}

      {offer && (
        <dl className="facts" style={{ marginTop: 12 }}>
          <dt>Airtime balance</dt>
          <dd className="num">{balance === null ? (wallet.isError ? "Could not load" : "Loading...") : formatNaira(balance)}</dd>
          <dt>{offer.name} (VAT included)</dt>
          <dd className="num">{formatNaira(offer.priceKobo)}</dd>
          <dt className="facts__total">Balance after</dt>
          <dd className="num facts__total">{balance === null ? "Not known" : shortfall === 0 ? formatNaira(balance - offer.priceKobo) : "Not enough"}</dd>
        </dl>
      )}

      {wallet.isError && <ErrorNote onRetry={() => void wallet.refetch()}>The airtime balance could not be loaded, so nothing can be bought yet.</ErrorNote>}
      {shortfall !== null && shortfall > 0 && (
        <div className="alert alert--warn" style={{ marginTop: 12 }}>
          The airtime balance is short by <b className="num">{formatNaira(shortfall)}</b>. Ask the customer to top up {number} on RatelPay, then check again.
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginTop: 8 }}>
            <button type="button" className="btn btn--outline btn--sm" onClick={() => void wallet.refetch()} disabled={wallet.isFetching}>{wallet.isFetching ? "Checking..." : "Check the balance again"}</button>
            {isMock() && <button type="button" className="btn btn--outline btn--sm" onClick={() => { mockTopUp(line.lineId, shortfall); void wallet.refetch(); }}>Simulate a card top-up (mock only)</button>}
          </div>
        </div>
      )}
      {(line.state === "out_of_data" || line.state === "expired") && <p className="muted" style={{ marginTop: 12 }}>Internet comes back when RatelBSS next checks the line, not at this click.</p>}
      {buy.isError && <div className="alert alert--danger" role="alert" style={{ marginTop: 12 }}>Nothing was bought: {buy.error.message}. You can try again; it will not be charged twice.</div>}

      <div className="dialog__actions">
        <button type="button" className="btn btn--outline" onClick={onClose} disabled={buy.isPending}>Cancel</button>
        <button type="button" className="btn" disabled={!offer || shortfall !== 0 || buy.isPending} onClick={() => offer && buy.mutate(offer)}>
          {buy.isPending ? "Buying..." : kind === "plan" ? "Renew plan" : "Buy bundle"}
        </button>
      </div>
    </Dialog>
  );
}
