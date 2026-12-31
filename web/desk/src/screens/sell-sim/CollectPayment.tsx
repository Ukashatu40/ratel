import { useState } from "react";
import { Link } from "react-router";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { formatMsisdn, formatNaira, formatWAT } from "../../lib/format";
import { activateLine, buyPlan, firstPlanStatus, getWallet, isMock } from "./api";
import { mockTopUp } from "./mock";
import { Stepper } from "./Stepper";
import type { CreatedLine, Plan, Purchase } from "./types";

const PAY_URL: string = import.meta.env.VITE_PAY_PAGE_URL ?? `${window.location.origin}/pay`;

interface Props { line: CreatedLine; customerName: string; plan: Plan; onAnother?: () => void }

// Wallet funding stays separate from the sale. Never treat a cashier's click as a credit.
// Only the first purchase uses a stable line-scoped reference. Later renewals use their own keys.
export function CollectPayment({ line, customerName, plan, onAnother }: Props) {
  const queryClient = useQueryClient();
  const id = line.lineId;
  const [purchase, setPurchase] = useState<Purchase | null>(null);
  const status = useQuery({
    queryKey: ["initial-sale", id, plan.planId, plan.priceKobo],
    queryFn: () => firstPlanStatus(line, plan),
    staleTime: 0, gcTime: 0, retry: false,
  });
  const paid = !!purchase || status.data === "paid";
  const wallet = useQuery({
    queryKey: ["wallet", id], queryFn: () => getWallet(id),
    enabled: !paid && status.data === "unpaid" && !status.isError,
    staleTime: 0, refetchInterval: 5000,
  });

  const finish = useMutation({
    retry: false,
    mutationFn: async () => {
      // A second agent may have finished the sale since the page opened.
      const state = await firstPlanStatus(line, plan);
      if (state === "active") return line.expiresAt;
      if (state === "review" || (paid && state !== "paid")) throw new Error("Check the line and its payment history with a supervisor.");
      if (state === "unpaid") {
        const funds = await getWallet(id);
        if (funds.balanceKobo !== funds.ledgerSumKobo || funds.balanceKobo < plan.priceKobo) {
          throw new Error("Check the wallet balance and ledger before continuing.");
        }
        const result = await buyPlan(id, plan.planId, `first-plan-${id}`);
        setPurchase(result);
        if (result.priceKobo !== plan.priceKobo) throw new Error("Check the purchase price before activation.");
      }
      const activated = await activateLine(id, `first-activation-${id}`);
      if (activated.state !== "active") throw new Error("Check the current line status.");
      return activated.expiresAt;
    },
    onSettled: () => {
      for (const queryKey of [["wallet", id], ["dashboard"], ["lines"], ["line", String(id)], ["initial-sale", id]]) {
        void queryClient.invalidateQueries({ queryKey });
      }
    },
  });

  if (finish.isSuccess || status.data === "active") {
    const ends = finish.data ?? purchase?.validTo ?? line.expiresAt;
    return (
      <div className="sell">
        <h1>Line activated</h1>
        <div className="card sell-done">
          <h2>{formatMsisdn(line.msisdn)}</h2>
          <div className="sell-kv"><span>Customer</span><span>{customerName}</span></div>
          <div className="sell-kv"><span>Plan</span><span>{plan.name}</span></div>
          {ends != null && <div className="sell-kv"><span>Plan ends</span><span>{formatWAT(ends)}</span></div>}
          {purchase && <div className="sell-kv"><span>Paid from the wallet</span><span>{formatNaira(purchase.priceKobo)}</span></div>}
          {purchase && purchase.vatKobo > 0 && <div className="sell-kv"><span>of which VAT</span><span>{formatNaira(purchase.vatKobo)}</span></div>}
          <p className="muted" style={{ margin: "14px 0" }}>Insert the SIM. Check mobile data and a call before handover.</p>
          <div className="sell-actions">
            <Link className="btn btn--outline" to={`/lines/${id}`}>View line</Link>
            {onAnother && <button type="button" className="btn" onClick={onAnother}>Sell another SIM</button>}
          </div>
        </div>
      </div>
    );
  }

  const balance = wallet.data?.balanceKobo;
  const shortfall = balance == null ? null : Math.max(0, plan.priceKobo - balance);
  const mismatch = wallet.data && wallet.data.ledgerSumKobo !== balance;
  const locked = status.isError || status.data === "review" || (paid && status.data === "unpaid" && !finish.isPending);
  const busy = finish.isPending || status.isFetching;
  const funded = shortfall === 0 && !mismatch && !wallet.isError;
  return (
    <div className="sell">
      <Stepper current={2} />
      <div className="card sell-done">
        <h2>Payment and activation</h2>
        <div className="sell-kv"><span>Customer</span><b>{customerName}</b></div>
        <div className="sell-kv"><span>Number</span><b>{formatMsisdn(line.msisdn)}</b></div>
        <div className="sell-kv"><span>First plan</span><b>{plan.name}</b></div>
        {busy ? <p role="status">{finish.isPending ? "Completing sale…" : "Checking sale…"}</p>
          : locked ? <div role="alert" className="alert alert--warn">Sale needs review. Check customer eligibility, plan and allowance before collecting money. <button type="button" className="btn btn--outline" onClick={() => void status.refetch()}>Check again</button></div>
          : paid ? <p className="alert alert--ok" role="status">Plan paid. Do not take another payment. Only activation remains.</p>
          : <>
            <div className="sell-kv"><span>Plan price including VAT</span><b>{formatNaira(plan.priceKobo)}</b></div>
            <div className="sell-kv"><span>Wallet balance</span><b>{balance == null ? "Checking…" : formatNaira(balance)}</b></div>
            {wallet.isError || mismatch ? <p role="alert">Wallet unconfirmed. Check with a supervisor before collecting payment.</p>
              : shortfall !== null && shortfall > 0 && !finish.isError && <>
                <div className="sell-kv"><span>Wallet shortfall</span><b>{formatNaira(shortfall)}</b></div>
                <p>Confirm the receipt for cash, POS or transfer in the shop register. Apply the matching voucher once on <a className="btn btn--outline" href={PAY_URL} target="_blank" rel="noopener noreferrer">RatelPay</a> for this number. The wallet refreshes automatically.</p>
                {isMock() && <button type="button" className="btn btn--outline" onClick={() => { mockTopUp(id, shortfall); void wallet.refetch(); }} disabled={wallet.isFetching}>Simulate a card top-up (mock only)</button>}
              </>}
            <button type="button" className="btn btn--outline" disabled={wallet.isFetching} onClick={() => { void wallet.refetch(); void status.refetch(); }}>Refresh sale</button>
          </>}
        {finish.isError && <p role="alert" className="alert alert--warn">Sale incomplete. Do not collect again. {finish.error.message}</p>}
        {!locked && <div className="sell-actions" style={{ marginTop: 16 }}>
          <button type="button" className="btn" disabled={busy || !status.data || (!paid && !funded)} onClick={() => finish.mutate()}>
            {paid ? "Activate paid line" : `Buy plan for ${formatNaira(plan.priceKobo)} and activate`}
          </button>
        </div>}
      </div>
    </div>
  );
}
