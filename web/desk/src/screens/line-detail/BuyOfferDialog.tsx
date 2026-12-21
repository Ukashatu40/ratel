import { useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Dialog } from "../../components/Dialog";
import { ErrorNote } from "../../components/TableStates";
import { useToast } from "../../components/toastContext";
import { keyFor, type KeySlot } from "../../lib/api";
import { formatGB, formatMsisdn, formatNaira } from "../../lib/format";
import { getBundles } from "../plans/api";
import { buyOffer, getPlansOnSale, getWallet, isMock, type OfferToBuy } from "../sell-sim/api";
import { mockTopUp } from "../sell-sim/mock";
import { changePlan } from "./api";
import type { LineDetail } from "./types";

interface Choice extends OfferToBuy { name: string; dataBytes: number }

const days = (n: number) => `${n} ${n === 1 ? "day" : "days"}`;

// Renew the line's plan, move it to another plan, or add a bundle. A purchase is paid from the line's airtime balance
// (POST /v1/lines/{id}/purchases, the operation the first sale uses). The dialog shows the sum before it is taken:
// balance, price with VAT, balance after. Nothing is shown as bought until the API says so, and a retry of the same
// purchase reuses its key, so it cannot be charged twice.
//
// A plan other than the line's own is two requests: the line is moved (POST /v1/lines/{id}/plan, which takes no
// money), then the new plan is bought. If the purchase then fails the line has still moved, and the dialog says so.
// "Change plan only" moves the line and buys nothing, for a customer who will pay later.
export function BuyOfferDialog({ kind, line, onClose }: { kind: "plan" | "bundle"; line: LineDetail; onClose: () => void }) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const slot = useRef<KeySlot>({ signature: null, key: null });
  const moveSlot = useRef<KeySlot>({ signature: null, key: null });
  const [bundleId, setBundleId] = useState<string | null>(null);
  const [planId, setPlanId] = useState<string | null>(null);
  const [movedTo, setMovedTo] = useState<string | null>(null); // the plan's name, once the line has moved in this dialog

  const wallet = useQuery({ queryKey: ["wallet", line.lineId], queryFn: () => getWallet(line.lineId) });
  const plans = useQuery({ queryKey: ["plans", "on_sale"], queryFn: getPlansOnSale, enabled: kind === "plan" });
  const bundles = useQuery({ queryKey: ["bundles"], queryFn: getBundles, enabled: kind === "bundle" });
  const onSale = bundles.data?.filter((b) => b.status === "on_sale") ?? [];
  const plansOnSale = plans.data ?? [];

  // The line's own plan is chosen to begin with, when it is still sold. A retired plan cannot be renewed.
  const ownOnSale = plansOnSale.some((p) => p.planId === line.planId);
  const chosenPlan = plansOnSale.find((p) => p.planId === (planId ?? (ownOnSale ? line.planId : null)));
  const moving = chosenPlan !== undefined && chosenPlan.planId !== line.planId;

  const picked = onSale.find((b) => b.bundleId === bundleId);
  const offer: Choice | null = kind === "plan"
    ? (chosenPlan ? { kind: "plan", id: chosenPlan.planId, name: chosenPlan.name, priceKobo: chosenPlan.priceKobo, validityDays: chosenPlan.validityDays, dataBytes: chosenPlan.dataBytes } : null)
    : (picked ? { kind: "bundle", id: picked.bundleId, name: picked.name, priceKobo: picked.priceKobo, validityDays: picked.validityDays, dataBytes: picked.dataBytes } : null);

  const refreshLine = () => {
    void queryClient.invalidateQueries({ queryKey: ["line", String(line.lineId)] });
    void queryClient.invalidateQueries({ queryKey: ["lines"] });
  };
  // Asked again with the same key after a lost reply, the move changes nothing and answers as before.
  const moveLine = async (o: Choice) => {
    await changePlan(String(line.lineId), o.id, keyFor(moveSlot.current, `move:${o.id}`));
    setMovedTo(o.name);
    refreshLine();
  };

  const buy = useMutation({
    mutationFn: async (o: Choice) => {
      if (o.kind === "plan" && o.id !== line.planId) await moveLine(o);
      return buyOffer(line.lineId, o, keyFor(slot.current, `${o.kind}:${o.id}`));
    },
    onSuccess: (_, o) => {
      refreshLine();
      void queryClient.invalidateQueries({ queryKey: ["wallet"] });
      void queryClient.invalidateQueries({ queryKey: ["ledger"] });
      void queryClient.invalidateQueries({ queryKey: ["dashboard"] });
      toast(`${o.name} bought for ${formatMsisdn(line.msisdn)}`);
      onClose();
    },
  });
  const move = useMutation({
    mutationFn: moveLine,
    onSuccess: (_, o) => {
      toast(`${formatMsisdn(line.msisdn)} moved to ${o.name}`);
      onClose();
    },
  });

  const balance = wallet.data?.balanceKobo ?? null;
  const shortfall = offer && balance !== null ? Math.max(0, offer.priceKobo - balance) : null;
  const number = formatMsisdn(line.msisdn);
  const loading = kind === "plan" ? plans.isPending : bundles.isPending;
  const failed = kind === "plan" ? plans.isError : bundles.isError;
  const busy = buy.isPending || move.isPending;

  return (
    <Dialog wide title={kind === "plan" ? `Renew or change the plan for ${number}` : `Buy a bundle for ${number}`} onClose={onClose}>
      <p className="muted" style={{ margin: "4px 0 12px" }}>
        {kind === "plan" ? `${line.customerName} gets a new period of the plan chosen here. A plan purchase or change turns off auto-renewal. Enable it separately with the customer’s consent.` : `${line.customerName} gets extra data on top of ${line.planName}.`} The price comes out of the line’s airtime balance.
      </p>

      {loading && <div className="skeleton" style={{ height: 96, borderRadius: 6 }} aria-busy="true" />}
      {failed && <ErrorNote onRetry={() => void (kind === "plan" ? plans.refetch() : bundles.refetch())}>{kind === "plan" ? "The plans could not be loaded." : "The bundles could not be loaded."}</ErrorNote>}

      {kind === "plan" && plans.isSuccess && (plansOnSale.length === 0 ? <p className="alert alert--warn">No plan is on sale.</p> : (
        <>
          {!ownOnSale && <p className="alert alert--warn" style={{ marginBottom: 12 }}>{line.planName || "This line's plan"} is no longer sold, so it cannot be renewed. Choose the plan this line moves to.</p>}
          <fieldset className="choice-list">
            <legend>Plan</legend>
            {plansOnSale.map((p) => (
              <label key={p.planId} className="choice">
                <input type="radio" name="plan" value={p.planId} checked={chosenPlan?.planId === p.planId} onChange={() => setPlanId(p.planId)} disabled={busy} />
                <span className="choice__name">{p.name}{p.planId === line.planId && " (current plan)"}<small className="muted">{formatGB(p.dataBytes)}, {days(p.validityDays)}, up to {p.speedDlMbps} Mbps</small></span>
                <span className="num">{formatNaira(p.priceKobo)}</span>
              </label>
            ))}
          </fieldset>
          {moving && <p className="muted" style={{ marginTop: 12 }}>The line moves from {line.planName || "its plan"} to {chosenPlan.name}. Its new speed reaches the phone the next time it attaches (switch it off and on).</p>}
        </>
      ))}

      {kind === "bundle" && bundles.isSuccess && (onSale.length === 0 ? <p className="alert alert--warn">No bundle is on sale.</p> : (
        <fieldset className="choice-list">
          <legend>Bundle</legend>
          {onSale.map((b) => (
            <label key={b.bundleId} className="choice">
              <input type="radio" name="bundle" value={b.bundleId} checked={bundleId === b.bundleId} onChange={() => setBundleId(b.bundleId)} />
              <span className="choice__name">{b.name}<small className="muted">{formatGB(b.dataBytes)}, {days(b.validityDays)}</small></span>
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
      {buy.isError && (
        <div className="alert alert--danger" role="alert" style={{ marginTop: 12 }}>
          {movedTo ? `The line was moved to ${movedTo}, but nothing was bought: ` : "Nothing was bought: "}{buy.error.message}. You can try again; it will not be charged twice.
        </div>
      )}
      {move.isError && <div className="alert alert--danger" role="alert" style={{ marginTop: 12 }}>The plan was not changed: {move.error.message}. You can try again.</div>}

      <div className="dialog__actions">
        <button type="button" className="btn btn--outline" onClick={onClose} disabled={busy}>{movedTo ? "Close" : "Cancel"}</button>
        {kind === "plan" && moving && offer && (
          <button type="button" className="btn btn--outline" disabled={busy} onClick={() => move.mutate(offer)}>{move.isPending ? "Changing..." : "Change plan only"}</button>
        )}
        <button type="button" className="btn" disabled={!offer || shortfall !== 0 || busy} onClick={() => offer && buy.mutate(offer)}>
          {buy.isPending ? "Buying..." : kind === "bundle" ? "Buy bundle" : moving ? "Change plan and buy" : "Renew plan"}
        </button>
      </div>
    </Dialog>
  );
}
