import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Dialog } from "../../components/Dialog";
import { Badge } from "../../components/ui";
import { newIdempotencyKey } from "../../lib/api";
import { useCan } from "../../lib/permissions";
import { getInterconnect, setInterconnect } from "./api";
import type { Interconnect } from "./realApi";
import type { LineDetail } from "./types";

export function InterconnectControl({ lineKey, line }: { lineKey: string; line: LineDetail }) {
  const can = useCan();
  const client = useQueryClient();
  const key = ["line", lineKey, "interconnect"];
  const [choice, setChoice] = useState<Interconnect | null>(null);
  const status = useQuery({ queryKey: key, queryFn: () => getInterconnect(lineKey), staleTime: 0 });
  const save = useMutation({
    mutationFn: (current: Interconnect) => setInterconnect(lineKey, current, newIdempotencyKey()),
    onSuccess: next => client.setQueryData(key, next),
    onSettled: () => {
      setChoice(null);
      void client.invalidateQueries({ queryKey: ["line", lineKey] });
    },
  });
  const access = status.data;
  if (status.isError) return <div className="alert alert--warn" role="alert">
    Interconnect status unavailable. <button type="button" className="btn btn--sm btn--outline"
      disabled={status.isFetching} onClick={() => void status.refetch()}>Retry</button>
  </div>;
  if (!access) return <div className="muted" role="status">Checking outgoing interconnect…</div>;
  const editable = can("manage_interconnect") && line.state !== "terminated" && (access.can_enable || access.enabled);
  const label = access.enabled ? "Turn off interconnect" : "Turn on interconnect";
  const state = !access.can_enable && access.enabled ? "Paused" : access.enabled ? "On" : "Off";
  return <section className="card ld-renewal ld-interconnect" aria-label="Outgoing interconnect">
    <div>
      <div className="ld-access-heading" aria-live="polite">
        <strong>Outgoing interconnect</strong>
        <Badge tone={state === "On" ? "green" : state === "Paused" ? "amber" : "grey"}>{state}</Badge>
      </div>
      <div className="muted">{access.can_enable
        ? "Controls outgoing calls to other Nigerian networks. Incoming calls, Ratel calls and SMS stay unchanged."
        : access.enabled ? "Permission saved. Calls stay blocked while the line is out of service."
        : "Available for provisioned lines in the Ratel voice range."}</div>
      {save.isError && <div role="alert">Change unconfirmed. Review the latest status before retrying.</div>}
    </div>
    {editable && <button type="button" className="btn btn--outline btn--sm"
      disabled={save.isPending || status.isFetching}
      onClick={() => { save.reset(); setChoice(access); }}>{label}</button>}
    {choice && <Dialog title={choice.enabled ? "Turn off interconnect?" : "Turn on interconnect?"}
      onClose={() => { if (!save.isPending) setChoice(null); }}>
      <p>{choice.enabled
        ? <>Block new calls from <strong>{line.msisdn}</strong> to other Nigerian networks? Calls already connected will continue.</>
        : <>Allow <strong>{line.msisdn}</strong> to call other Nigerian networks? RatelPlus may incur carrier costs even when airtime charging is off.</>}</p>
      <p className="muted">This change applies only to this line. It does not change charging.</p>
      <div className="ld-renewal-actions">
        <button type="button" className="btn btn--outline" disabled={save.isPending} onClick={() => setChoice(null)}>Cancel</button>
        <button type="button" className="btn" disabled={save.isPending} onClick={() => save.mutate(choice)}>
          {save.isPending ? "Saving…" : choice.enabled ? "Confirm turn off" : "Confirm turn on"}
        </button>
      </div>
    </Dialog>}
  </section>;
}
