import { useState, type FormEvent } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Dialog } from "../../components/Dialog";
import { useToast } from "../../components/toastContext";
import { formatCount } from "../../lib/format";
import { calls as callsWord } from "../network/callWords";
import { exportCallRecords, getRecordsSummary } from "./api";
import { rangeProblem, rangeWords, todayInLagos } from "./days";
import type { ExportedFile, RecordFilter } from "./types";

const REASON_MAX = 200; // the audit log's limit
const REASON_MIN = 3;

function save(file: ExportedFile): void {
  const url = URL.createObjectURL(file.blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = file.name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

// Taking everyone's calls out of RatelDesk (bss_export_call_records). Auditors only, and never without a reason: the
// export, the reason, the row count and the file's checksum go into the audit log before the file is handed over.
// The file holds the days on the page, or one day chosen here, with the page's filters either way.
export function ExportDialog({ filter, onClose }: { filter: RecordFilter; onClose: () => void }) {
  const toast = useToast();
  const [reason, setReason] = useState("");
  const [which, setWhich] = useState<"page" | "day">("page");
  const [day, setDay] = useState(filter.lastDay);
  const today = todayInLagos();
  const wanted: RecordFilter = which === "day" ? { ...filter, firstDay: day, lastDay: day } : filter;
  const dayError = which === "day" ? (rangeProblem(wanted) ? "Choose a day." : day > today ? "That day has not come yet." : null) : null;
  const why = reason.replace(/\s+/g, " ").trim();
  const filtered = filter.endReasons.length > 0 || filter.type !== undefined || filter.network !== undefined || filter.route !== undefined || filter.number !== undefined || filter.prefix !== undefined;
  // How many calls will leave: the same search the file is made from, added up.
  const count = useQuery({ queryKey: ["call-records", "summary", wanted], queryFn: () => getRecordsSummary(wanted), enabled: dayError === null });
  const calls = dayError === null && count.data ? count.data.totals.calls : null;
  const run = useMutation({
    mutationFn: () => exportCallRecords(wanted, why),
    onSuccess: (file) => {
      save(file);
      toast(`${file.rows === null ? "The calls were" : `${callsWord(file.rows)} ${file.rows === 1 ? "was" : "were"}`} exported. The export is in the audit log.`);
      onClose();
    },
  });
  const ready = why.length >= REASON_MIN && dayError === null && !run.isPending;
  const submit = (e: FormEvent) => { e.preventDefault(); if (ready) run.mutate(); };
  return (
    <Dialog title="Export call records" wide onClose={onClose} preventClose={run.isPending}>
      <form onSubmit={submit}>
        <fieldset className="rec-which">
          <legend>Which days?</legend>
          <label><input type="radio" name="rec-which" checked={which === "page"} onChange={() => setWhich("page")} /> The days on the page: {rangeWords(filter)}</label>
          <label><input type="radio" name="rec-which" checked={which === "day"} onChange={() => setWhich("day")} /> One day only</label>
          {which === "day" && (
            <div className="field rec-which__day">
              <label htmlFor="rec-day">Day</label>
              <input id="rec-day" className="input" type="date" max={today} value={day} aria-invalid={dayError !== null} onChange={(e) => setDay(e.target.value)} />
              {dayError && <span className="field__error" role="alert">{dayError}</span>}
            </div>
          )}
        </fieldset>
        {dayError === null && (
          <p aria-live="polite">
            {calls === null ? "The calls" : <b>{callsWord(calls)}</b>} from {rangeWords(wanted)}{filtered ? ", with the filters on the page," : ""} will be saved as one CSV file:
            who called whom, when, through which carrier and at what cost.
          </p>
        )}
        <p className="muted rec-export-note">Your name, this reason, the number of calls and the file's checksum are recorded in the audit log. Keep the file as carefully as the records themselves.</p>
        <div className="field">
          <label htmlFor="rec-reason">Why is this export needed?</label>
          <textarea id="rec-reason" className="input" rows={2} maxLength={REASON_MAX} value={reason} onChange={(e) => setReason(e.target.value)} aria-describedby="rec-reason-hint" autoFocus required />
          <span id="rec-reason-hint" className="field__hint">For example: checking the December invoice from a carrier. {formatCount(REASON_MAX - reason.length)} characters left.</span>
        </div>
        {run.isError && <p className="field__error" role="alert">Not exported: {run.error.message}</p>}
        <div className="dialog__actions">
          <button type="button" className="btn btn--outline" onClick={onClose} disabled={run.isPending}>Cancel</button>
          <button type="submit" className="btn" disabled={!ready}>{run.isPending ? "Preparing the file..." : "Export"}</button>
        </div>
      </form>
    </Dialog>
  );
}
