import type { ReactNode } from "react";
import { formatMsisdn, formatNaira } from "../../lib/format";
import { WELCOME_DATA_LABEL } from "./types";
import type { FreeSim, Plan } from "./types";

interface Props { sim: FreeSim | null; msisdn: string; plan: Plan | null; welcome?: boolean; children: ReactNode }

// The plan's price is what the wallet is debited and already includes the VAT (the API splits it when the plan is bought).
export function OrderSummary({ sim, msisdn, plan, welcome, children }: Props) {
  const rows: [string, string][] = [
    ["SIM (ICCID)", sim?.iccid ?? "Not chosen yet"],
    ["Number", msisdn ? formatMsisdn(msisdn) : "Not chosen yet"],
  ];
  if (welcome) rows.push(["Data", WELCOME_DATA_LABEL], ["Airtime", "₦500"]);
  else rows.push([plan?.name ?? "Plan", plan ? formatNaira(plan.priceKobo) : "Not chosen yet"]);
  return (
    <aside className="card sell-summary" aria-label="Order summary">
      <h2>{welcome ? "SIM registration" : "Order summary"}</h2>
      {rows.map(([k, v]) => <div className="sell-kv" key={k}><span>{k}</span><span>{v}</span></div>)}
      {welcome ? <div className="sell-kv sell-kv--total"><b>Welcome package</b><b>Included</b></div>
        : <div className="sell-kv sell-kv--total"><b>Total (VAT included)</b><b>{plan ? formatNaira(plan.priceKobo) : "-"}</b></div>}
      {children}
    </aside>
  );
}
