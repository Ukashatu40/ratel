import { useDeferredValue, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { formatMsisdn } from "../../lib/format";
import { getLines } from "../lines/api";

// Find a line by name, phone number, ICCID or IMSI and pick it to see its wallet and its ledger entries.
export function LineFinder({ onPick }: { onPick: (lineId: string) => void }) {
  const [text, setText] = useState("");
  const term = useDeferredValue(text.trim());
  const { data, isFetching, isError } = useQuery({ queryKey: ["wallet-line-search", term], queryFn: () => getLines({ q: term, tab: "all", page: 1, pageSize: 6 }), enabled: term.length >= 2 });
  return (
    <div className="wal-finder">
      <div className="field" style={{ marginBottom: 0 }}>
        <label htmlFor="wallet-find">Find a line’s airtime balance</label>
        <input id="wallet-find" className="input" type="search" autoComplete="off" value={text} onChange={(e) => setText(e.target.value)} placeholder="Name, phone number, ICCID or IMSI" />
      </div>
      <div role="status">
        {isFetching && <p className="muted">Searching...</p>}
        {isError && <p className="field__error">The lines could not be searched. Try again.</p>}
        {term.length >= 2 && data?.items.length === 0 && <p className="muted">No line matches "{term}".</p>}
      </div>
      {term.length >= 2 && data && data.items.length > 0 && (
        <ul className="finds" aria-label="Lines that match">
          {data.items.map((l) => (
            <li key={l.lineId}>
              <button type="button" className="find" onClick={() => { onPick(String(l.lineId)); setText(""); }}>
                <b className="num">{formatMsisdn(l.msisdn)}</b><span className="muted">{l.customerName}, {l.planName}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
