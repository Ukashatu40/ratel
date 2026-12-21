import { useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { keyFor, type KeySlot } from "../../lib/api";
import { createLine, getWelcomePlan } from "./api";
import { registerWelcome } from "./registerWelcome";
import { WelcomeActivation } from "./WelcomeActivation";
import { CollectPayment } from "./CollectPayment";
import { CustomerCard, CustomerStep } from "./CustomerStep";
import { OrderSummary } from "./OrderSummary";
import { PlanStep } from "./PlanStep";
import { SimNumberStep } from "./SimNumberStep";
import { PageHeader } from "../../components/PageHeader";
import { Stepper } from "./Stepper";
import type { Customer, FreeSim, Plan } from "./types";
import "./SellSimScreen.css";

// What the SIM goes into. A desk phone with WiFi needs router mode (ADR 0019) for its WiFi to reach the
// internet; a phone must not have it, or it gets no internet. It can be changed later on the line's page.
export function DeviceChoice({ deskPhone, onChange }: { deskPhone: boolean; onChange: (v: boolean) => void }) {
  return (
    <fieldset className="card sell-device">
      <legend><h2>Device</h2></legend>
      <label className="sell-device__opt">
        <input type="radio" name="device" checked={!deskPhone} onChange={() => onChange(false)} />
        <span><b>Phone</b><span className="muted">A mobile phone or tablet.</span></span>
      </label>
      <label className="sell-device__opt">
        <input type="radio" name="device" checked={deskPhone} onChange={() => onChange(true)} />
        <span><b>Desk phone with WiFi</b><span className="muted">A fixed wireless desk phone that shares its internet over WiFi.</span></span>
      </label>
    </fieldset>
  );
}

export default function SellSimScreen() {
  const queryClient = useQueryClient();
  const [setup, setSetup] = useState(false);
  const [customer, setCustomer] = useState<Customer | null>(null);
  const [sim, setSim] = useState<FreeSim | null>(null);
  const [msisdn, setMsisdn] = useState("");
  const [selectedPlan, setPlan] = useState<Plan | null>(null);
  const registration = useQuery({
    queryKey: ["welcome-plan"], queryFn: getWelcomePlan, retry: false, gcTime: 0, refetchOnWindowFocus: false,
  });
  const welcome = !!registration.data;
  const plan = registration.data ?? selectedPlan;
  const [deskPhone, setDeskPhone] = useState(false); // router mode (ADR 0019): only for desk phones with WiFi
  const slot = useRef<KeySlot>({ signature: null, key: null }); // one key per distinct sale; a retry of the same sale reuses it

  const eligible = customer?.kycStatus === "verified" && !customer.blocked;
  const create = useMutation({
    retry: false,
    mutationFn: async () => {
      if (!eligible || !customer || !sim || !msisdn || !plan) throw new Error("Review the customer, SIM and plan.");
      const req = { customerId: customer.id, iccid: sim.iccid, msisdn, planId: plan.planId, ...(deskPhone ? { routerDevice: true } : {}) };
      const line = await createLine(req, keyFor(slot.current, JSON.stringify(req)));
      if (line.planId !== req.planId || line.msisdn !== msisdn || line.imsi !== sim.imsi) throw new Error("Check the reserved SIM and number.");
      if (!welcome) return { line, plan, welcome };
      try {
        return { line: await registerWelcome(line), plan, welcome };
      } catch {
        // Keep the reservation even if activation failed or its response was lost.
        return { line, plan, welcome };
      }
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["dashboard"] });
      void queryClient.invalidateQueries({ queryKey: ["lines"] });
      void queryClient.invalidateQueries({ queryKey: ["stock"] });
    },
  });

  const reset = () => {
    setSetup(false); setCustomer(null); setSim(null); setMsisdn(""); setPlan(null); setDeskPhone(false);
    slot.current = { signature: null, key: null };
    create.reset();
  };

  if (create.isSuccess) {
    const { line, plan, welcome } = create.data;
    return welcome
      ? <WelcomeActivation line={line} customerName={customer!.name} failed={line.state !== "active"} onAnother={reset} />
      : <CollectPayment key={line.lineId} line={line} customerName={customer!.name} plan={plan} onAnother={reset} />;
  }
  if (registration.isPending) return <p role="status">Checking registration package…</p>;
  if (registration.isError) return <div role="alert" className="alert alert--warn">
    Registration package unavailable. <button type="button" className="btn" onClick={() => void registration.refetch()}>Try again</button>
  </div>;

  return (
    <div className="sell">
      <PageHeader title={welcome ? "Register SIM" : "Sell SIM"} context={setup ? (welcome ? "Confirm the SIM, number and device. The welcome package starts on activation." : "Check the SIM, device and plan with the customer before creating the line.") : "Find an existing customer first. Only verified customers can proceed."} />
      <Stepper welcome={welcome} current={setup ? 1 : 0} onGo={create.isPending ? undefined : () => setSetup(false)} />
      {!setup ? (
        <div className="sell-done">
          {!customer ? <CustomerStep onSelect={setCustomer} /> : <>
            <CustomerCard customer={customer} onChange={reset} />
            {!eligible && (
              <div className="alert alert--danger" role="alert" style={{ marginTop: 14 }}>
                {customer.blocked ? "Customer blocked. Refer to a supervisor." : "KYC is not verified. Review this record in Customers."} Do not collect payment.
              </div>
            )}
            <div className="sell-actions" style={{ marginTop: 16 }}>
              <button type="button" className="btn" disabled={!eligible} onClick={() => setSetup(true)}>Continue</button>
            </div>
          </>}
        </div>
      ) : (
        <div className="sell__grid">
          <fieldset className="sell__main" disabled={create.isPending} style={{ border: 0, padding: 0, margin: 0 }}>
            {customer && <CustomerCard customer={customer} />}
            <SimNumberStep sim={sim} msisdn={msisdn} onSim={setSim} onMsisdn={setMsisdn} />
            {sim && msisdn && <>
              <DeviceChoice deskPhone={deskPhone} onChange={setDeskPhone} />
              {!welcome && <><h2>First plan</h2><PlanStep plan={plan} onPlan={setPlan} /></>}
            </>}
          </fieldset>
          <OrderSummary welcome={welcome} sim={sim} msisdn={msisdn} plan={plan}>
            <div className="sell-kv"><span>Device</span><b>{deskPhone ? "Desk phone with WiFi" : "Phone"}</b></div>
            <p className="muted" style={{ marginTop: 12 }}>{welcome ? "The seven days start when the SIM first connects to Ratelplus. Airtime is available immediately." : "Creating the line reserves the SIM and number. No wallet charge yet."}</p>
            {create.isError && <div className="alert alert--danger" role="alert">Creation unconfirmed. Check Lines before retrying the same sale. {create.error.message}</div>}
            <div className="sell-actions" style={{ marginTop: 16 }}>
              <button type="button" className="btn btn--outline" disabled={create.isPending} onClick={() => setSetup(false)}>Back</button>
              <button type="button" className="btn sell-actions__main" disabled={!eligible || !sim || !msisdn || !plan || create.isPending} onClick={() => create.mutate()}>
                {welcome ? (create.isPending ? "Registering…" : "Register and activate") : create.isPending ? "Creating..." : "Create line"}
              </button>
            </div>
          </OrderSummary>
        </div>
      )}
    </div>
  );
}
