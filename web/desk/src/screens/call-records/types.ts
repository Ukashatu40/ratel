import type { EndReason } from "../../lib/callResults";
import type { CallNetwork, CallType, NetworkCall } from "../network/types";

// The Call records page (ADR 0023): every finished call with its carrier and its cost, over whole Lagos days.
// A carrier a call was offered to, with that carrier's own final code once it gave one. The last one carried or ended it.
export interface Attempt { carrier: string; sipCode: number | null }

// Rated: what the call costs under the tariff of its start. It takes no money. Null until the call job has rated it.
// Charged: the money taken. Null while call charging is off.
export interface CallRecord extends NetworkCall {
  route: string | null;
  attempts: Attempt[];
  seconds: number; // answered time
  rateKoboPerMin: number | null;
  ratedKobo: number | null;
  tariffRevision: number | null;
  chargedKobo: number | null;
}
export interface CallRecordPage { items: CallRecord[]; nextCursor: string | null }

// Days are YYYY-MM-DD by the Lagos calendar, both included. `route`: a carrier's name, or "none" for calls with no carrier.
// `number` finds a whole number or the last digits of one; `prefix` finds numbers that begin with it (0803). Never both.
export interface RecordFilter { firstDay: string; lastDay: string; endReasons: EndReason[]; type?: CallType; network?: CallNetwork; route?: string; number?: string; prefix?: string }

export interface RouteTotals { calls: number; answered: number; seconds: number; ratedKobo: number; unrated: number }
// How calls that were not answered ended. `carrierCode` is the carrier's own code where it was kept: a carrier's 503
// reaches the call server as 500.
export interface Outcome { carrierCode: number | null; sipCode: number | null; endReason: string; calls: number }
export interface RouteSummary extends RouteTotals { route: string | null; outcomes: Outcome[] }
export interface RecordsSummary { generatedAt: number; firstDay: string; lastDay: string; totals: RouteTotals; routes: RouteSummary[] }

export interface ExportedFile { blob: Blob; name: string; rows: number | null; sha256: string | null }
