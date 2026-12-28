import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Dialog } from "../../components/Dialog";
import { ErrorNote } from "../../components/TableStates";
import { ApiError, newIdempotencyKey } from "../../lib/api";
import { formatGB, formatMsisdn, formatNaira, formatWAT } from "../../lib/format";
import { getBundles } from "../plans/api";
import { grantData } from "./api";
import type { GrantChoice, GrantReason, LineDetail } from "./types";

const reasons: Record<GrantReason, string> = {
  goodwill: "Customer goodwill", service_recovery: "Service recovery", promotion: "Promotion", testing: "Network testing",
};

function volume(bytes: number) {
  return bytes >= 1e12 && bytes % 1e12 === 0 ? (bytes / 1e12) + " TB" : formatGB(bytes);
}

function terms(bytes: number, days: number) {
  return volume(bytes) + " · " + days + (days === 1 ? " day" : " days");
}

export function GrantDataDialog({ line, lineKey, onClose }: {
  line: LineDetail; lineKey: string; onClose: () => void;
}) {
  const cache = useQueryClient();
  const bundles = useQuery({ queryKey: ["bundles"], queryFn: getBundles, staleTime: 0 });
  const offers = bundles.data?.filter(b => b.status === "on_sale" && b.dataBytes > 0) ?? [];
  const [chosen, setChosen] = useState("");
  const [reason, setReason] = useState<GrantReason | "">("");
  const [review, setReview] = useState<{ choice: GrantChoice; key: string } | null>(null);
  const selected = offers.find(b => b.bundleId === chosen);
  const save = useMutation({
    mutationFn: ({ choice, key }: { choice: GrantChoice; key: string }) => grantData(lineKey, choice, key),
    retry: false,
    onSuccess: () => {
      void cache.invalidateQueries({ queryKey: ["line", lineKey] });
      void cache.invalidateQueries({ queryKey: ["lines"] });
      void cache.invalidateQueries({ queryKey: ["dashboard"] });
    },
  });
  const receipt = save.data;
  const refused = save.error instanceof ApiError && [400, 401, 403, 404, 409, 422].includes(save.error.status);
  const uncertain = save.isError && !refused;

  return <Dialog title={receipt ? "Data granted" : review ? "Confirm complimentary data" : "Grant complimentary data"}
    onClose={onClose} preventClose={save.isPending}>
    <p className="ld-grant-line">Recipient <strong className="num">{formatMsisdn(line.msisdn)}</strong></p>
    {receipt ? <>
      <div role="status">
        <strong>{receipt.name} · {volume(receipt.data_bytes)}</strong>
        <p>Expires {formatWAT(receipt.valid_to)}. No airtime was deducted.</p>
        <p>SMS queued from 555 with the data amount and expiry.</p>
        <p className="muted">Recorded in History as #{receipt.bucket_id}.</p>
      </div>
      <div className="dialog__actions"><button type="button" className="btn" onClick={onClose}>Done</button></div>
    </> : review ? <>
      <dl className="ld-grant-review">
        <dt>Bundle</dt><dd>{review.choice.name}</dd>
        <dt>Allowance</dt><dd>{terms(review.choice.dataBytes, review.choice.validityDays)}</dd>
        <dt>Reason</dt><dd>{reasons[review.choice.reason]}</dd>
        <dt>Airtime deduction</dt><dd>{formatNaira(0)}</dd>
        <dt>Notification</dt><dd>SMS from 555</dd>
      </dl>
      <p>This one-time bundle starts immediately. The current plan, existing data and auto-renewal settings stay unchanged.</p>
      {save.isError && <div className="alert alert--danger" role="alert">
        {refused ? save.error.message : "The result is unconfirmed. Retry here to check the same grant, or check History before starting another."}
      </div>}
      <div className="dialog__actions">
        <button type="button" className="btn btn--outline" disabled={save.isPending} onClick={onClose}>Close</button>
        {!uncertain && <button type="button" className="btn btn--outline" disabled={save.isPending}
          onClick={() => { save.reset(); setReview(null); void bundles.refetch(); }}>Back</button>}
        {!refused && <button type="button" className="btn" disabled={save.isPending} onClick={() => save.mutate(review)}>
          {save.isPending ? "Granting…" : uncertain ? "Retry same grant" : "Confirm grant"}
        </button>}
      </div>
    </> : <>
      {bundles.isPending ? <p role="status">Loading data bundles…</p> : bundles.isError ?
        <ErrorNote onRetry={() => void bundles.refetch()}>Could not load data bundles.</ErrorNote> :
        !offers.length ? <p className="alert alert--warn">No data bundles are on sale.</p> :
        <div className="field">
          <label htmlFor="grant-offer">Data bundle</label>
          <select className="input" id="grant-offer" value={chosen} onChange={e => setChosen(e.target.value)}>
            <option value="">Select a bundle</option>
            {offers.map(b => <option key={b.bundleId} value={b.bundleId}>{b.name} · {terms(b.dataBytes, b.validityDays)}</option>)}
          </select>
        </div>}
      <div className="field">
        <label htmlFor="grant-reason">Reason for the grant</label>
        <select id="grant-reason" className="input" value={reason} onChange={e => setReason(e.target.value as GrantReason | "")}>
          <option value="">Select a reason</option>
          {Object.entries(reasons).map(([value, name]) => <option key={value} value={value}>{name}</option>)}
        </select>
      </div>
      <p className="muted">No airtime will be deducted. Your account and reason will appear in line history.</p>
      <div className="dialog__actions">
        <button type="button" className="btn btn--outline" onClick={onClose}>Cancel</button>
        <button type="button" className="btn" disabled={!selected || !reason || !bundles.isSuccess || bundles.isFetching}
          onClick={() => { if (selected && reason) setReview({ choice: { ...selected, reason }, key: newIdempotencyKey() }); }}>
          Review grant
        </button>
      </div>
    </>}
  </Dialog>;
}
