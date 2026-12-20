import { useQuery } from "@tanstack/react-query";
import { CollectPayment } from "../sell-sim/CollectPayment";
import { firstPlanStatus, getPlan, getWelcomePlan } from "../sell-sim/api";
import { WelcomeActivation } from "../sell-sim/WelcomeActivation";
import type { LineDetail } from "./types";

// Resume a reserved SIM. Existing paid activations keep their original allowance.
export function ContinueSale({ line }: { line: LineDetail }) {
  const current = { lineId: line.lineId, imsi: line.imsi, msisdn: line.msisdn, planId: line.planId, state: line.state, expiresAt: line.planEndsEpoch };
  const sale = useQuery({
    queryKey: ["initial-sale", line.lineId, "resume", line.planId], retry: false, gcTime: 0,
    queryFn: async () => {
      const welcome = await getWelcomePlan();
      const plan = welcome?.planId === line.planId ? welcome : await getPlan(line.planId);
      if (!plan) throw new Error("Check this line’s plan.");
      if (!welcome) return { plan, included: false };
      const status = await firstPlanStatus(current, plan);
      if (status === "paid" || status === "active") return { plan, included: false };
      if (status !== "unpaid" || welcome.planId !== line.planId) throw new Error("Review the customer and package before activation.");
      return { plan, included: true };
    },
  });
  if (sale.isPending) return <div className="card skeleton" style={{ height: 120 }} aria-busy="true" />;
  if (sale.isError) return <div role="alert" className="alert alert--danger">Registration needs review. {sale.error.message} <button type="button" className="btn" onClick={() => void sale.refetch()}>Check again</button></div>;
  return sale.data.included
    ? <WelcomeActivation key={line.lineId} line={current} customerName={line.customerName} />
    : <CollectPayment key={line.lineId} line={current} customerName={line.customerName} plan={sale.data.plan} />;
}
