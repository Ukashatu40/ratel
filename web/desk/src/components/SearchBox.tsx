import { useEffect, useState, type FormEvent, type ReactNode } from "react";
import { Icon } from "./ui";

const WAIT_MS = 250; // after the last key, before the list is asked again
const AT_LEAST = 2; // one character matches too much to be worth a request

interface Props {
  label: string; // the accessible name: "Search lines"
  placeholder: string;
  value: string; // the term in force (usually from the address bar)
  onSearch: (term: string) => void;
  note?: ReactNode; // beside the box: "12 matches"
  autoFocus?: boolean;
}

// One search box for every list. It searches 250 ms after typing stops, from two characters on, and at once on Enter
// or when cleared. The term in force is the caller's (the address bar); the box only holds what is being typed.
export function SearchBox({ label, placeholder, value, onSearch, note, autoFocus }: Props) {
  const [draft, setDraft] = useState(value);
  const [sent, setSent] = useState(value);
  const [seen, setSeen] = useState(value);
  if (value !== seen) { // the term changed from outside (the top bar's search, Back): show it, unless it is our own
    setSeen(value);
    if (value !== sent) { setDraft(value); setSent(value); }
  }

  useEffect(() => {
    const term = draft.trim();
    if (term === sent.trim() || (term.length > 0 && term.length < AT_LEAST)) return;
    const timer = setTimeout(() => { setSent(draft); onSearch(term); }, WAIT_MS);
    return () => clearTimeout(timer);
  }, [draft, sent, onSearch]);

  const apply = (term: string) => { setDraft(term); setSent(term); onSearch(term.trim()); };
  const submit = (e: FormEvent) => { e.preventDefault(); apply(draft); };

  return (
    <form className="searchbox" role="search" onSubmit={submit}>
      <Icon name="search" size={16} />
      <input type="search" name="q" autoComplete="off" value={draft} onChange={(e) => setDraft(e.target.value)} placeholder={placeholder} aria-label={label} autoFocus={autoFocus} />
      {draft && <button type="button" className="searchbox__clear" aria-label="Clear the search" onClick={() => apply("")}>✕</button>}
      {note && <span className="searchbox__note muted">{note}</span>}
    </form>
  );
}
