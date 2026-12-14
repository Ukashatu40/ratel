import { useDeferredValue, useRef, useState, type FormEvent } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Badge, type Tone } from "../../components/ui";
import { keyFor, newIdempotencyKey, type KeySlot } from "../../lib/api";
import { maskNin } from "../../lib/format";
import { checkNin } from "../customers/api";
import { NIN_OUTCOME_TEXT, ninNextStep, type NinCheckResult } from "../customers/types";
import { createCustomer, searchCustomers } from "./api";
import type { Customer, KycStatus, NewCustomer } from "./types";

const KYC_TONE: Record<KycStatus, Tone> = { verified: "green", pending: "amber", rejected: "red" };
const KycBadge = ({ status }: { status: KycStatus }) => <Badge tone={KYC_TONE[status]}>{status[0].toUpperCase() + status.slice(1)}</Badge>;

// The customer card shown at the top of every step once someone is chosen.
export function CustomerCard({ customer, onChange }: { customer: Customer; onChange?: () => void }) {
  return (
    <div className="card sell-customer">
      <div>
        <h2>Customer</h2>
        <div className="sell-customer__name">{customer.name}</div>
        <div className="muted">{customer.idNumber && <>{customer.idType} {maskNin(customer.idNumber)} &nbsp;|&nbsp; </>}{customer.phone} &nbsp;|&nbsp; {customer.email || "no email"}</div>
        {customer.address && <div className="muted">{customer.address}</div>}
        {onChange && <button type="button" className="btn btn--outline btn--sm" style={{ marginTop: 10 }} onClick={onChange}>Change customer</button>}
      </div>
      <div className="sell-customer__kyc">
        <div className="muted">KYC status</div>
        <KycBadge status={customer.kycStatus} />
        <div className="muted" style={{ marginTop: 6 }}>Blocked: {customer.blocked ? "yes" : "no"}</div>
      </div>
    </div>
  );
}

const EMPTY = { name: "", phone: "", email: "", idNumber: "", dateOfBirth: "", stateOfOrigin: "", lga: "", address: "" };
const ORDER = ["name", "phone", "idNumber", "dateOfBirth", "stateOfOrigin", "lga", "email", "address"] as const; // the order the fields are shown in
// For the NCC monthly KYC report: BIA does not return them, so they are typed here.
const STATES = [
  "Abia", "Adamawa", "Akwa Ibom", "Anambra", "Bauchi", "Bayelsa", "Benue", "Borno", "Cross River", "Delta", "Ebonyi", "Edo",
  "Ekiti", "Enugu", "FCT", "Gombe", "Imo", "Jigawa", "Kaduna", "Kano", "Katsina", "Kebbi", "Kogi", "Kwara", "Lagos", "Nasarawa",
  "Niger", "Ogun", "Ondo", "Osun", "Oyo", "Plateau", "Rivers", "Sokoto", "Taraba", "Yobe", "Zamfara",
];
const today = () => new Date().toISOString().slice(0, 10);
// A real calendar day in YYYY-MM-DD, not in the future and not before 1900.
const isBirthDate = (v: string) => /^\d{4}-\d{2}-\d{2}$/.test(v) && !Number.isNaN(Date.parse(`${v}T00:00:00Z`)) && new Date(`${v}T00:00:00Z`).toISOString().startsWith(v) && v >= "1900-01-01" && v <= today();

interface Registered { customer: Customer; result?: NinCheckResult; error?: string }

// Registering checks the NIN with BIA straight away (decided 2026-12-14): a match on name and date of birth
// verifies the customer. Anything else is shown here, and the customer is still registered with KYC pending.
async function registerAndCheck(input: NewCustomer, key: string): Promise<Registered> {
  const customer = await createCustomer(input, key);
  try {
    const result = await checkNin(customer.id, newIdempotencyKey());
    return { customer: { ...customer, kycStatus: result.kycStatus }, result };
  } catch (e) {
    return { customer, error: e instanceof Error && e.message ? e.message : "no answer" };
  }
}

function NewCustomerForm({ onCreated, onCancel }: { onCreated: (c: Customer) => void; onCancel: () => void }) {
  const [form, setForm] = useState(EMPTY);
  const [errors, setErrors] = useState<Partial<Record<keyof typeof EMPTY, string>>>({});
  const slot = useRef<KeySlot>({ signature: null, key: null }); // a retry of the same customer reuses its key
  const [registered, setRegistered] = useState<Registered | null>(null);
  const create = useMutation({
    mutationFn: (input: NewCustomer) => registerAndCheck(input, keyFor(slot.current, JSON.stringify(input))),
    onSuccess: (r) => (r.result?.outcome === "matched" && r.result.kycStatus === "verified" ? onCreated(r.customer) : setRegistered(r)),
  });
  const set = (k: keyof typeof EMPTY) => (e: { target: { value: string } }) => setForm({ ...form, [k]: e.target.value });

  const submit = (e: FormEvent) => {
    e.preventDefault();
    const next: typeof errors = {};
    if (!form.name.trim()) next.name = "Enter the customer's full name";
    if (form.phone.replace(/\D/g, "").length < 10) next.phone = "Enter a valid phone number";
    if (!/^\d{11}$/.test(form.idNumber)) next.idNumber = "A NIN has 11 digits"; // NIN is captured at registration
    if (!isBirthDate(form.dateOfBirth)) next.dateOfBirth = "Enter the date of birth on the NIN slip"; // checked with the NIN
    if (!STATES.includes(form.stateOfOrigin)) next.stateOfOrigin = "Choose the state of origin"; // for the NCC KYC report
    if (!form.lga.trim()) next.lga = "Enter the local government area";
    if (!/^\S+@\S+\.\S+$/.test(form.email.trim())) next.email = "Enter an email address"; // the API requires one
    if (!form.address.trim()) next.address = "Enter the customer's address";
    setErrors(next);
    const firstWrong = ORDER.find((k) => next[k]);
    if (firstWrong) document.getElementById(`cust-${firstWrong}`)?.focus(); // take the person to the first field to fix
    if (Object.keys(next).length === 0) create.mutate({ ...form, name: form.name.trim(), email: form.email.trim(), lga: form.lga.trim(), idType: "NIN" });
  };

  const field = (k: keyof typeof EMPTY, label: string, props: { placeholder?: string; inputMode?: "numeric" | "tel" | "email"; type?: "tel" | "email" | "date"; autoComplete?: string; maxLength?: number; min?: string; max?: string } = {}) => (
    <div className="field">
      <label htmlFor={`cust-${k}`}>{label}</label>
      <input id={`cust-${k}`} name={k} className="input" required value={form[k]} onChange={set(k)} aria-invalid={errors[k] ? true : undefined} aria-describedby={errors[k] ? `cust-${k}-error` : undefined} {...props} />
      {errors[k] && <span id={`cust-${k}-error`} className="field__error">{errors[k]}</span>}
    </div>
  );

  if (registered) {
    const { customer, result, error } = registered;
    return (
      <div className="card">
        <h2>{customer.name} is registered</h2>
        {result ? (
          <div className={`alert ${result.outcome === "matched" ? "alert--ok" : "alert--warn"}`} role="status">
            {NIN_OUTCOME_TEXT[result.outcome]} {ninNextStep(result)}
          </div>
        ) : (
          <div className="alert alert--warn" role="status">The NIN could not be checked ({error}). KYC stays pending; you can check it again from Customers.</div>
        )}
        <div className="sell-actions">
          <button type="button" className="btn" onClick={() => onCreated(customer)}>Continue with this customer</button>
        </div>
      </div>
    );
  }

  return (
    <form className="card" onSubmit={submit} noValidate>
      <h2>Register a new customer</h2>
      <p className="muted" style={{ margin: "2px 0 12px", fontSize: 13 }}>Every field is needed.</p>
      <div className="sell-form">
        {field("name", "Full name", { autoComplete: "off" })}
        {field("phone", "Phone number", { type: "tel", inputMode: "tel", placeholder: "+234 ...", autoComplete: "off" })}
        {field("idNumber", "NIN (11 digits)", { inputMode: "numeric", autoComplete: "off", maxLength: 11 })}
        {field("dateOfBirth", "Date of birth", { type: "date", autoComplete: "off", min: "1900-01-01", max: today() })}
        <div className="field">
          <label htmlFor="cust-stateOfOrigin">State of origin</label>
          <select id="cust-stateOfOrigin" name="stateOfOrigin" className="input" required value={form.stateOfOrigin} onChange={set("stateOfOrigin")} aria-invalid={errors.stateOfOrigin ? true : undefined} aria-describedby={errors.stateOfOrigin ? "cust-stateOfOrigin-error" : undefined}>
            <option value="">Choose...</option>
            {STATES.map((st) => <option key={st} value={st}>{st}</option>)}
          </select>
          {errors.stateOfOrigin && <span id="cust-stateOfOrigin-error" className="field__error">{errors.stateOfOrigin}</span>}
        </div>
        {field("lga", "LGA", { autoComplete: "off", maxLength: 80 })}
        {field("email", "Email", { type: "email", inputMode: "email", autoComplete: "off" })}
      </div>
      {field("address", "Address", { autoComplete: "off" })}
      {create.isError && <div className="alert alert--danger" role="alert" style={{ marginBottom: 12 }}>The customer was not saved{create.error instanceof Error && create.error.message ? `: ${create.error.message}` : "."} Check the details and try again; nothing is saved twice.</div>}
      <div className="sell-actions">
        <button type="button" className="btn btn--outline" onClick={onCancel}>Cancel</button>
        <button type="submit" className="btn" disabled={create.isPending}>{create.isPending ? "Saving and checking the NIN..." : "Save and select customer"}</button>
      </div>
      <p className="muted" style={{ marginTop: 10, fontSize: 13 }}>The NIN is checked with BIA when you save: if the name and date of birth match, KYC is verified at once. Otherwise KYC stays pending for an admin.</p>
    </form>
  );
}

export function CustomerStep({ onSelect }: { onSelect: (c: Customer) => void }) {
  const [q, setQ] = useState("");
  const [creating, setCreating] = useState(false);
  const term = useDeferredValue(q.trim());
  const { data, isFetching, isError } = useQuery({ queryKey: ["customers", term], queryFn: () => searchCustomers(term), enabled: term.length >= 2 });

  if (creating) return <NewCustomerForm onCreated={onSelect} onCancel={() => setCreating(false)} />;
  return (
    <div className="card">
      <div className="sell-split">
        <h2>Find the customer</h2>
        <button type="button" className="btn btn--outline btn--sm" onClick={() => setCreating(true)}>Register a new customer</button>
      </div>
      <input className="input" type="search" autoComplete="off" autoFocus placeholder="Search by name or phone number" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search customers" />
      <div className="sell-results" aria-live="polite">
        {term.length >= 2 && isError && <p className="field__error">The customers could not be searched. Try again.</p>}
        {term.length < 2 && <p className="muted">Type at least 2 characters.</p>}
        {term.length >= 2 && isFetching && !data && <p className="muted">Searching...</p>}
        {term.length >= 2 && data?.length === 0 && <p className="muted">No customer found. Use "Register a new customer".</p>}
        {data?.map((c) => (
          <button type="button" key={c.id} className="sell-result" onClick={() => onSelect(c)}>
            <span><b>{c.name}</b><br /><span className="muted">{c.phone}{c.idNumber && <> &nbsp;|&nbsp; {c.idType} {maskNin(c.idNumber)}</>}</span></span>
            <span className="sell-result__tags"><KycBadge status={c.kycStatus} />{c.blocked && <Badge tone="red">Blocked</Badge>}</span>
          </button>
        ))}
      </div>
    </div>
  );
}