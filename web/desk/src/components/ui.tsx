import type { ReactNode } from "react";
import type { LineState } from "../screens/dashboard/types";
import type { KycStatus } from "../screens/sell-sim/types";

export type Tone = "green" | "red" | "amber" | "blue" | "grey";
export const Badge = ({ tone, children }: { tone: Tone; children: ReactNode }) => <span className={`badge badge--${tone}`}>{children}</span>;

// A line's state, in words. The API's own names (out_of_data) are never shown.
const LINE_STATE_LABEL: Record<LineState, string> = {
  awaiting_activation: "Awaiting activation", active: "Active", out_of_data: "Out of data", suspended: "Suspended", expired: "Expired", terminated: "Terminated",
};
// Colour by what the customer has (docs/desk-design-system.md, approved 2026-12-08): green in full service, amber when
// service is reduced, red only when the line is blocked, blue before it starts, grey once it has ended.
const STATE_TONE: Record<LineState, Tone> = { active: "green", out_of_data: "amber", expired: "amber", suspended: "red", awaiting_activation: "blue", terminated: "grey" };
// The signal arc from the Ratel logo: three arcs in full service, fewer as service is reduced. Null: dotted (not started).
const STATE_ARCS: Record<LineState, number | null> = { active: 3, out_of_data: 2, expired: 1, suspended: 0, awaiting_activation: null, terminated: 0 };
const ARC_RADII = [4, 8, 12];

// State is never colour alone: the word is always there, and the arc says the same thing by shape.
export function StateBadge({ state }: { state: LineState }) {
  const arcs = STATE_ARCS[state];
  return (
    <span className={`line-state line-state--${STATE_TONE[state]}`}>
      <svg viewBox="0 0 16 16" aria-hidden="true">
        {ARC_RADII.map((r, i) => <path key={r} className={arcs === null ? "dotted" : i < arcs ? "on" : undefined} d={`M2 ${14 - r} A ${r} ${r} 0 0 1 ${2 + r} 14`} />)}
      </svg>
      {LINE_STATE_LABEL[state]}
    </span>
  );
}

const ICONS = {
  dashboard: <><rect x="3" y="3" width="7" height="9" rx="1.5" /><rect x="14" y="3" width="7" height="5" rx="1.5" /><rect x="14" y="12" width="7" height="9" rx="1.5" /><rect x="3" y="16" width="7" height="5" rx="1.5" /></>,
  sim: <><path d="M6 3h8l4 4v14H6z" /><rect x="9" y="12" width="6" height="6" rx="1" /></>,
  lines: <path d="M4 20v-4M9 20v-8M14 20V8M19 20V4" />,
  customers: <><circle cx="12" cy="8" r="4" /><path d="M4 21c0-4 4-6 8-6s8 2 8 6" /></>,
  plans: <><path d="M12 3l9 5-9 5-9-5z" /><path d="M3 13l9 5 9-5" /></>,
  stock: <><path d="M3 8l9-5 9 5v9l-9 5-9-5z" /><path d="M3 8l9 5 9-5M12 13v9" /></>,
  wallet: <><rect x="3" y="6" width="18" height="14" rx="3" /><path d="M3 10h18" /><circle cx="16.5" cy="15" r="1.2" /></>,
  reports: <path d="M4 20V10M10 20V4M16 20v-7M22 20H2" />,
  staff: <path d="M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z" />,
  menu: <path d="M4 7h16M4 12h16M4 17h16" />,
  collapse: <><rect x="3" y="4" width="18" height="16" rx="2" /><path d="M9 4v16" /></>,
  search: <><circle cx="11" cy="11" r="6.5" /><path d="M16 16l4.5 4.5" /></>,
  signOut: <><path d="M10 4H6a2 2 0 00-2 2v12a2 2 0 002 2h4" /><path d="M15 8l4 4-4 4M19 12H9" /></>,
  calls: <><path d="M5 4h4l2 5-2.5 1.5a11 11 0 005 5L15 13l5 2v4a2 2 0 01-2 2A16 16 0 013 6a2 2 0 012-2z" /></>,
  network: <><path d="M12 20v-8" /><path d="M8.5 8.5a5 5 0 017 0M5.5 5.5a9 9 0 0113 0" /><circle cx="12" cy="11.5" r="1.2" /><path d="M8 20h8" /></>,
};
export type IconName = keyof typeof ICONS;
export const Icon = ({ name, size = 18 }: { name: IconName; size?: number }) => (
  <svg viewBox="0 0 24 24" width={size} height={size} fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">{ICONS[name]}</svg>
);

const KYC_TONE: Record<KycStatus, Tone> = { verified: "green", pending: "amber", rejected: "red" };
export const KycBadge = ({ status }: { status: KycStatus }) => <Badge tone={KYC_TONE[status]}>{status[0].toUpperCase() + status.slice(1)}</Badge>;
