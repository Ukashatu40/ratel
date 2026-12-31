import { useEffect, useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { ErrorNote } from "../../components/TableStates";
import { Badge } from "../../components/ui";
import { formatCount, formatMsisdn } from "../../lib/format";
import { getFreeSims, numberStanding, searchFreeNumbers } from "./api";
import { matchingNumber, typedDigits } from "./pairing";
import { SIMS_SHOWN as SHOWN, type FreeSim, type NumberStanding } from "./types";

interface Props { sim: FreeSim | null; msisdn: string; onSim: (s: FreeSim | null) => void; onMsisdn: (n: string) => void }

const FEWEST = 3; // digits before the Desk searches the number stock on the server
const WHY_NOT: Record<Exclude<NumberStanding, "available">, string> = {
  in_use: "is in use by another line",
  quarantined: "is resting after an earlier line and cannot be given out yet",
  not_in_stock: "is not in Ratelplus's number stock",
};

// Another free number for a SIM whose own number cannot be used. The search runs on the server, over the whole stock.
function OtherNumber({ onPick }: { onPick: (msisdn: string) => void }) {
  const [typed, setTyped] = useState("");
  const digits = typedDigits(typed);
  const found = useQuery({ queryKey: ["stock", "numbers", "free", digits], queryFn: () => searchFreeNumbers(digits), enabled: digits.length >= FEWEST });
  return (
    <div className="field" style={{ marginTop: 12 }}>
      <label htmlFor="other-number">Digits of another free number</label>
      <input id="other-number" className="input" inputMode="numeric" autoComplete="off" value={typed} onChange={(e) => setTyped(e.target.value)} aria-describedby="other-number-hint" />
      <span id="other-number-hint" className="field__hint">At least {FEWEST} digits.</span>
      {found.isFetching && <p className="muted" role="status">Looking...</p>}
      {found.isError && <ErrorNote onRetry={() => void found.refetch()}>The numbers could not be searched.</ErrorNote>}
      {found.data?.length === 0 && <p className="muted" role="status">No free number holds {digits}.</p>}
      {found.data && found.data.length > 0 && (
        <ul className="finds" aria-label="Free numbers">
          {found.data.map((n) => <li key={n}><button type="button" className="find" onClick={() => onPick(n)}><span className="num">{formatMsisdn(n)}</span><span className="muted">Use this number</span></button></li>)}
        </ul>
      )}
    </div>
  );
}

// Step 2: the first 20 free SIMs are listed, each with the number that belongs to it. Typing the last digits printed on
// the SIM (or of its number) narrows the list. Picking a SIM checks that its number is free.
export function SimNumberStep({ sim, msisdn, onSim, onMsisdn }: Props) {
  const [typed, setTyped] = useState("");
  const digits = typedDigits(typed);
  const [settled, setSettled] = useState("");
  useEffect(() => {
    const timer = setTimeout(() => setSettled(digits), 180);
    return () => clearTimeout(timer);
  }, [digits]);
  const waiting = digits !== "" && digits !== settled;
  const sims = useQuery({
    queryKey: ["stock", "sims", "in_stock", digits],
    queryFn: () => getFreeSims(digits),
    enabled: !sim && !waiting,
  });
  const [other, setOther] = useState(false);
  const check = useMutation({
    mutationFn: (s: FreeSim) => numberStanding(matchingNumber(s.imsi)),
  });
  // A late answer for a SIM the agent left must not update a different sale.
  const verify = (s: FreeSim) => check.mutate(s, {
    onSuccess: (standing) => { if (standing === "available") onMsisdn(matchingNumber(s.imsi)); },
  });
  const pick = (s: FreeSim) => { onSim(s); onMsisdn(""); setOther(false); verify(s); };
  const clear = () => { onSim(null); onMsisdn(""); setOther(false); check.reset(); };

  if (sim) {
    const own = matchingNumber(sim.imsi);
    return (
      <div className="card">
        <h2>SIM and number</h2>
        <dl className="facts" style={{ margin: "12px 0" }}>
          <dt>SIM (ICCID)</dt><dd className="num">{sim.iccid}</dd>
          <dt>Batch</dt><dd>{sim.batch}</dd>
          <dt>Number</dt>
          <dd className="num">{msisdn ? <>{formatMsisdn(msisdn)} <Badge tone="green">Free</Badge></> : check.isPending ? <span className="muted" role="status">Checking {formatMsisdn(own)}...</span> : <span className="muted">Not chosen yet</span>}</dd>
        </dl>
        {msisdn && msisdn !== own && <p className="alert alert--warn">This is not the SIM's own number ({formatMsisdn(own)}). Write the number on the SIM pack before you hand it over.</p>}
        {!msisdn && check.isError && <ErrorNote onRetry={() => verify(sim)}>The number {formatMsisdn(own)} could not be checked.</ErrorNote>}
        {!msisdn && check.isIdle && <button type="button" className="btn btn--outline btn--sm" onClick={() => verify(sim)}>Check the SIM's number</button>}
        {!msisdn && check.isSuccess && check.data !== "available" && (
          <div className="alert alert--warn" role="alert">
            This SIM's own number, <b className="num">{formatMsisdn(own)}</b>, {WHY_NOT[check.data]}. A SIM is sold with its own number, so choose a different SIM if you can.
            {!other && <div style={{ marginTop: 8 }}><button type="button" className="btn btn--outline btn--sm" onClick={() => setOther(true)}>Use another number for this SIM</button></div>}
          </div>
        )}
        {!msisdn && other && <OtherNumber onPick={onMsisdn} />}
        <div style={{ marginTop: 12 }}><button type="button" className="btn btn--outline btn--sm" onClick={clear} disabled={check.isPending}>Choose a different SIM</button></div>
      </div>
    );
  }

  const loading = waiting || sims.isFetching || sims.isPending;
  const found = !loading && sims.isSuccess ? sims.data : [];
  const shown = found.slice(0, SHOWN);
  return (
    <div className="card">
      <h2>SIM and number</h2>
      {!loading && sims.isError && <ErrorNote onRetry={() => void sims.refetch()}>The SIM stock could not be loaded.</ErrorNote>}
      <div className="field" style={{ marginTop: 12 }}>
        <label htmlFor="sim-find">Last digits on the SIM card, or of its number</label>
        <input id="sim-find" className="input" type="search" inputMode="numeric" autoComplete="off" autoFocus value={typed} onChange={(e) => setTyped(e.target.value)} aria-describedby="sim-find-hint" />
        <span id="sim-find-hint" className="field__hint">
          Search all free SIMs by the ICCID printed on the card or by phone number.
        </span>
      </div>
      <div role="status">
        {loading && <p className="muted">Searching SIM stock...</p>}
        {found.length > SHOWN && <p className="muted">Showing the first {SHOWN} {digits ? "matches" : "free SIMs"}. Type more digits to narrow the list.</p>}
        {found.length > 0 && found.length <= SHOWN && <p className="muted">{formatCount(found.length)} free {found.length === 1 ? "SIM" : "SIMs"} {digits ? `matching ${digits}` : "in stock"}.</p>}
        {!loading && sims.isSuccess && found.length === 0 && (
          <p className="alert alert--warn">
            {digits
              ? `No free SIM ends with ${digits}. Check the digits. The SIM may already be sold, or its batch may not be imported yet.`
              : "No free SIM is in stock. An admin imports SIM batches under Stock & Vouchers."}
          </p>
        )}
      </div>
      {shown.length > 0 && (
        <ul className="finds" aria-label={digits ? "SIMs that match" : "Free SIMs"}>
          {shown.map((s) => (
            <li key={s.iccid}>
              <button type="button" className="find" onClick={() => pick(s)}>
                <span><span className="num">ICCID {s.iccid}</span><small className="muted">Batch {s.batch}</small></span>
                <span className="num">{formatMsisdn(matchingNumber(s.imsi))}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
