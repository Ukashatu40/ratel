import { useRef, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { keyFor, type KeySlot } from "../../lib/api";
import { createLine } from "./api";
import { CollectPayment } from "./CollectPayment";
import { CustomerCard, CustomerStep } from "./CustomerStep";
import { OrderSummary } from "./OrderSummary";
import { PlanStep } from "./PlanStep";
import { SimNumberStep } from "./SimNumberStep";
import { PageHeader } from "../../components/PageHeader";
import { Stepper } from "./Stepper";
import type { Customer, FreeSim, Plan } from "./types";
import "./SellSimScreen.css";

const CONTINUE = ["Continue", "Continue", "Continue to review", "Create line"];
const KYC_MESSAGE = "A line cannot be activated until KYC is verified.";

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
  const [step, setStep] = useState(0);
  const [customer, setCustomer] = useState<Customer | null>(null);
  const [sim, setSim] = useState<FreeSim | null>(null);
  const [msisdn, setMsisdn] = useState("");
  const [plan, setPlan] = useState<Plan | null>(null);
  const [deskPhone, setDeskPhone] = useState(false); // router mode (ADR 0019): only for desk phones with WiFi
  const slot = useRef<KeySlot>({ signature: null, key: null }); // one key per distinct sale; a retry of the same sale reuses it

  const create = useMutation({
    mutationFn: () => {
      const req = { customerId: customer!.id, iccid: sim!.iccid, msisdn, planId: plan!.planId, ...(deskPhone ? { routerDevice: true } : {}) };
      return createLine(req, keyFor(slot.current, JSON.stringify(req)));
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["dashboard"] });
      void queryClient.invalidateQueries({ queryKey: ["lines"] });
      void queryClient.invalidateQueries({ queryKey: ["stock"] });
    },
  });

  const kycVerified = customer?.kycStatus === "verified";
  const blocked = customer?.blocked ?? false;
  // KYC hard gate: from the plan step onward the button stays disabled until the customer is verified.
  const canContinue = [!!customer && !blocked, !!sim && !!msisdn, !!plan && kycVerified && !blocked, !!plan && kycVerified && !blocked][step];

  const reset = () => {
    setStep(0); setCustomer(null); setSim(null); setMsisdn(""); setPlan(null); setDeskPhone(false);
    create.reset();
  };
  const next = () => (step < 3 ? setStep(step + 1) : create.mutate());

  if (create.isSuccess) return <CollectPayment line={create.data} customerName={customer!.name} plan={plan!} onAnother={reset} />;

  return (
    <div className="sell">
      <PageHeader title="Sell SIM" context="Customer, SIM and number, plan, then review. Nothing is charged until the plan is bought." />
      <Stepper current={step} onGo={setStep} />
      <div className="sell__grid">
        <div className="sell__main">
          {step === 0 && !customer && <CustomerStep onSelect={setCustomer} />}
          {step === 0 && customer && <CustomerCard customer={customer} onChange={() => setCustomer(null)} />}
          {step > 0 && customer && <CustomerCard customer={customer} />}
          {step === 1 && <SimNumberStep sim={sim} msisdn={msisdn} onSim={setSim} onMsisdn={setMsisdn} />}
          {step === 1 && <DeviceChoice deskPhone={deskPhone} onChange={setDeskPhone} />}
          {step === 2 && <PlanStep plan={plan} onPlan={setPlan} />}
          {step === 3 && (
            <div className="card">
              <h2>Review</h2>
              <p className="muted">Check the details on the right, then create the line. Next you collect the payment and activate it.</p>
              {plan && <p style={{ marginTop: 8 }}>{plan.name} for {customer?.name}, on {deskPhone ? "a desk phone with WiFi" : "a phone"}.</p>}
            </div>
          )}
        </div>

        <OrderSummary sim={sim} msisdn={msisdn} plan={plan}>
          {customer && step >= 2 && (!kycVerified || blocked) && (
            <div className="alert alert--danger" role="alert" style={{ margin: "14px 0" }}>
              <b>{blocked ? "This customer is blocked and cannot be sold a SIM." : KYC_MESSAGE}</b>
            </div>
          )}
          {create.isError && <div className="alert alert--danger" role="alert" style={{ margin: "14px 0" }}>The line was not created: {create.error.message}. You can try again; the sale will not be repeated.</div>}
          <div className="sell-actions" style={{ marginTop: 16 }}>
            {step > 0 && <button type="button" className="btn btn--outline" onClick={() => setStep(step - 1)} disabled={create.isPending}>Back</button>}
            <button type="button" className="btn sell-actions__main" onClick={next} disabled={!canContinue || create.isPending}>
              {create.isPending ? "Creating..." : CONTINUE[step]}
            </button>
          </div>
        </OrderSummary>
      </div>

    </div>
  );
}
