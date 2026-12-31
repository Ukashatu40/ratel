import { useRef, useState } from "react";
import { Link } from "react-router";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Dialog } from "../../components/Dialog";
import { Drawer } from "../../components/Drawer";
import { ErrorNote } from "../../components/TableStates";
import { Tabs } from "../../components/Tabs";
import { useToast } from "../../components/toastContext";
import { KycBadge } from "../../components/ui";
import { keyFor, newIdempotencyKey, type KeySlot } from "../../lib/api";
import { formatWAT, maskNin } from "../../lib/format";
import { useCan } from "../../lib/permissions";
import { checkNin, getCustomer, getCustomerHistory, setKyc } from "./api";
import { kycMovesFrom, NIN_OUTCOME_TEXT, ninNextStep } from "./types";

type Decision = "verified" | "rejected";
const TABS = [{ key: "details", label: "Details" }, { key: "history", label: "History" }] as const;
const REASON_MIN = 3;

// The confirmation for an identity decision. A decision cannot be taken back from the Desk, so it names the customer,
// says so, and takes the reason the API records with it: required to reject, optional to approve.
function KycDecisionDialog({ id, name, decision, onClose }: { id: string; name: string; decision: Decision; onClose: () => void }) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [reason, setReason] = useState("");
  const slot = useRef<KeySlot>({ signature: null, key: null }); // one key per distinct decision, so a retry cannot record it twice
  const rejecting = decision === "rejected";
  const decide = useMutation({
    mutationFn: () => {
      const sent = { status: decision, reason: reason.trim() || "Identity checked" }; // the API wants a reason with every decision
      return setKyc(id, sent, keyFor(slot.current, JSON.stringify(sent)));
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["customers"] }); // the list and its counts
      void queryClient.invalidateQueries({ queryKey: ["customer", id] }); // the drawer and its history
      void queryClient.invalidateQueries({ queryKey: ["dashboard"] });
      toast(rejecting ? `${name}'s identity rejected` : `${name}'s identity approved`);
      onClose();
    },
  });
  const tooShort = rejecting && reason.trim().length < REASON_MIN;
  return (
    <Dialog title={rejecting ? `Reject ${name}'s identity?` : `Approve ${name}'s identity?`} onClose={onClose}>
      <p className="muted" style={{ margin: "4px 0 12px" }}>
        {rejecting ? "A line cannot be activated for a customer whose identity is rejected." : "Lines can be activated for this customer once approved."} The decision is recorded with your name and cannot be taken back here.
      </p>
      <div className="field">
        <label htmlFor="kyc-reason">{rejecting ? "Reason (required)" : "Note (optional)"}</label>
        <textarea id="kyc-reason" className="input" rows={2} maxLength={200} value={reason} onChange={(e) => setReason(e.target.value)} aria-describedby="kyc-reason-hint" autoFocus />
        <span id="kyc-reason-hint" className="field__hint">For example: the name does not match the ID record. Never type the ID number here.</span>
      </div>
      {decide.isError && <div className="alert alert--danger" role="alert">Nothing was recorded: {decide.error.message}</div>}
      <div className="dialog__actions">
        <button type="button" className="btn btn--outline" onClick={onClose} disabled={decide.isPending}>Cancel</button>
        <button type="button" className={`btn ${rejecting ? "btn--danger" : "btn--success"}`} disabled={decide.isPending || tooShort} onClick={() => decide.mutate()}>
          {decide.isPending ? "Recording..." : rejecting ? "Reject identity" : "Approve identity"}
        </button>
      </div>
    </Dialog>
  );
}

// The NIN check with BIA (bss_check_nin). Each check is charged to the BIA wallet, so the button says so;
// a match verifies a pending customer. Anyone who may register customers may ask.
function NinCheck({ id, kycStatus }: { id: string; kycStatus: string }) {
  const queryClient = useQueryClient();
  const check = useMutation({
    mutationFn: () => checkNin(id, newIdempotencyKey()),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["customers"] });
      void queryClient.invalidateQueries({ queryKey: ["customer", id] });
      void queryClient.invalidateQueries({ queryKey: ["dashboard"] });
    },
  });
  const r = check.data;
  return (
    <div className="cust-nin">
      {kycStatus !== "verified" && (
        <button type="button" className="btn btn--outline" disabled={check.isPending} onClick={() => check.mutate()}>
          {check.isPending ? "Checking with BIA..." : "Check NIN with BIA"}
        </button>
      )}
      {r && <div className={`alert ${r.outcome === "matched" ? "alert--ok" : "alert--warn"}`} role="status">{NIN_OUTCOME_TEXT[r.outcome]} {ninNextStep(r)}</div>}
      {check.isError && <div className="alert alert--danger" role="alert">The NIN was not checked: {check.error.message}</div>}
    </div>
  );
}

// One customer beside the list: their details, their identity check, and what was done to the record and by whom.
export function CustomerDrawer({ id, onClose }: { id: string; onClose: () => void }) {
  const [tab, setTab] = useState<(typeof TABS)[number]["key"]>("details");
  const [deciding, setDeciding] = useState<Decision | null>(null);
  const can = useCan();
  const isAdmin = can("verify_kyc"); // only an admin may decide KYC (ADR 0014)
  const canRegister = can("create_customer"); // the NIN check is open to whoever may register customers

  const customer = useQuery({ queryKey: ["customer", id], queryFn: () => getCustomer(id) });
  const history = useQuery({ queryKey: ["customer", id, "history"], queryFn: () => getCustomerHistory(id) });

  const c = customer.data;
  const moves = c ? kycMovesFrom(c.kycStatus) : [];
  const registered = history.data?.find((e) => e.action === "Customer registered");
  return (
    <Drawer label="Customer" title={c ? c.name : "Customer"} onClose={onClose}>
      {customer.isPending && <div className="card skeleton" style={{ height: 200 }} aria-busy="true" />}
      {customer.isError && <ErrorNote onRetry={() => void customer.refetch()}>This customer could not be loaded.</ErrorNote>}

      {c && (
        <>
          <Tabs label="Parts of this customer" items={TABS} value={tab} onChange={setTab} />

          {tab === "details" && (
            <div className="cust-details">
              <dl className="facts">
                <dt>Identity check</dt><dd><KycBadge status={c.kycStatus} /></dd>
                <dt>{c.idType}</dt><dd className="num">{maskNin(c.idNumber)}</dd>
                <dt>Date of birth</dt><dd className="num">{c.dateOfBirth || <span className="muted">Not recorded (needed for the NIN check)</span>}</dd>
                <dt>Phone</dt><dd className="num">{c.phone}</dd>
                <dt>Email</dt><dd>{c.email || <span className="muted">None given</span>}</dd>
                <dt>Address</dt><dd>{c.address}</dd>
                {registered && <><dt>Registered</dt><dd>{formatWAT(registered.at)} by {registered.actor}</dd></>}
                <dt>Lines</dt><dd><Link className="cust-link" to={`/lines?q=${encodeURIComponent(c.name)}`}>Find this customer's lines</Link></dd>
                <dt>Blocked (separate from the identity check)</dt><dd>{c.blocked ? "Yes" : "No"}</dd>
              </dl>

              {canRegister && <NinCheck id={id} kycStatus={c.kycStatus} />}

              {moves.length === 0 ? (
                <div className="alert alert--warn">A KYC decision has already been recorded and cannot be taken back here. See the History tab for who made it and why.</div>
              ) : !isAdmin ? (
                <div className="alert alert--warn">Only an admin decides KYC. Ask one to open this customer.</div>
              ) : (
                <>
                  <div className="cust-actions">
                    <button type="button" className="btn btn--success" onClick={() => setDeciding("verified")}>Approve</button>
                    {moves.includes("rejected") && <button type="button" className="btn btn--outline" onClick={() => setDeciding("rejected")}>Reject</button>}
                  </div>
                  <p className="muted cust-note">Exact verification rules come from compliance (NCC SIM registration).</p>
                </>
              )}
            </div>
          )}

          {tab === "history" && (
            <>
              {history.isPending && <p className="muted" role="status">Loading...</p>}
              {history.isError && <ErrorNote onRetry={() => void history.refetch()}>The history could not be loaded.</ErrorNote>}
              {history.data?.length === 0 && <p className="muted">Nothing has been recorded for this customer yet.</p>}
              <ol className="timeline">
                {history.data?.map((e) => (
                  <li key={`${e.at}-${e.action}`}>
                    <b>{e.action}</b> by {e.actor}
                    <small>{formatWAT(e.at)}{e.reason ? ` | ${e.reason}` : ""}</small>
                  </li>
                ))}
              </ol>
            </>
          )}
        </>
      )}
      {deciding && c && <KycDecisionDialog key={deciding} id={id} name={c.name} decision={deciding} onClose={() => setDeciding(null)} />}
    </Drawer>
  );
}
