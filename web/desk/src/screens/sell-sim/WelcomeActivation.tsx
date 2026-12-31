import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router";
import { formatMsisdn } from "../../lib/format";
import { registerWelcome } from "./registerWelcome";
import { WELCOME_DATA_LABEL } from "./types";
import type { CreatedLine } from "./types";

interface Props {
  line: CreatedLine;
  customerName: string;
  failed?: boolean;
  onAnother?: () => void;
}

// Creation succeeded. Always resume the same line, including after a lost activation reply.
export function WelcomeActivation({ line, customerName, failed, onAnother }: Props) {
  const cache = useQueryClient();
  const retry = useMutation({
    retry: false, mutationFn: () => registerWelcome(line),
    onSettled: () => {
      for (const queryKey of [["dashboard"], ["lines"], ["line", String(line.lineId)], ["initial-sale", line.lineId], ["wallet", line.lineId]]) {
        void cache.invalidateQueries({ queryKey });
      }
    },
  });
  const active = line.state === "active" || retry.isSuccess;
  return (
    <div className="sell">
      <div className="card sell-done">
        <h2>{active ? "Line activated" : "Finish SIM registration"}</h2>
        <div className="sell-kv"><span>Customer</span><b>{customerName}</b></div>
        <div className="sell-kv"><span>Number</span><b>{formatMsisdn(line.msisdn)}</b></div>
        <div className="sell-kv"><span>Welcome data</span><b>{WELCOME_DATA_LABEL}</b></div>
        <div className="sell-kv"><span>Included airtime</span><b>₦500</b></div>
        {active ? <p role="status" className="alert alert--ok" style={{ marginTop: 14 }}>Insert the SIM. The seven days start on first network connection. Check mobile data and a call before handover.</p>
          : (failed || retry.isError) && <p role="alert" className="alert alert--warn">
            Activation unconfirmed. This SIM is reserved. Retry activation on this line.
            {retry.isError && ` ${retry.error.message}`}
          </p>}
        <div className="sell-actions" style={{ marginTop: 16 }}>
          {onAnother && <Link className="btn btn--outline" to={`/lines/${line.lineId}`}>View line</Link>}
          {!active && <button type="button" className="btn" disabled={retry.isPending} onClick={() => retry.mutate()}>
            {retry.isPending ? "Activating…" : failed || retry.isError ? "Retry activation" : "Activate SIM"}
          </button>}
          {active && onAnother && <button type="button" className="btn" onClick={onAnother}>Register another SIM</button>}
        </div>
      </div>
    </div>
  );
}
