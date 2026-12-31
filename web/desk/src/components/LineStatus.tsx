import { Badge, StateBadge } from "./ui";
import type { LineState } from "../screens/dashboard/types";

export function SimStatus({ state }: { state: LineState }) {
  // Administrative service, independent of current coverage or plan validity.
  const sim = state === "expired" || state === "out_of_data" ? "active" : state;
  return <StateBadge state={sim} />;
}

export function DataStatus({ state, pending }: { state: LineState; pending?: number }) {
  if (state === "terminated") return <Badge tone="grey">Ended</Badge>;
  if (state === "suspended") return <Badge tone="grey">Unavailable</Badge>;
  if (state === "awaiting_activation") return <Badge tone="grey">Not started</Badge>;
  if (pending) return <Badge tone="blue">Waiting for connection</Badge>;
  if (state === "expired") return <Badge tone="amber">Expired</Badge>;
  if (state === "out_of_data") return <Badge tone="amber">Out of data</Badge>;
  return <Badge tone="green">Active</Badge>;
}
