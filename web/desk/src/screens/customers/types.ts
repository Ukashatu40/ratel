import type { Customer, KycStatus } from "../sell-sim/types";

export type KycTab = "all" | KycStatus;

// A row of the list carries no NIN and no address (they are read one customer at a time).
export interface CustomerRow extends Customer { linesCount: number }

export interface CustomersQuery { q: string; tab: KycTab; page: number; pageSize: number }
// counts are for the current search, one number per tab
export interface CustomersPage { items: CustomerRow[]; total: number; counts: Record<KycTab, number> }

export interface CustomerHistoryEntry { at: number; action: string; actor: string; reason: string }
export interface KycDecision { status: "verified" | "rejected"; reason: string }

// The NIN check with BIA (bss_check_nin). A match of name and date of birth verifies a pending customer.
export type NinOutcome =
  | "matched" | "name_mismatch" | "dob_mismatch" | "name_and_dob_mismatch" | "dob_unreadable"
  | "not_found" | "no_dob" | "not_a_nin" | "provider_error" | "too_soon";
export interface NinCheckResult { outcome: NinOutcome; kycStatus: KycStatus; checked: boolean }

export const NIN_OUTCOME_TEXT: Record<NinOutcome, string> = {
  matched: "The NIN matches the NIMC record (name and date of birth).",
  name_mismatch: "The name does not match the NIMC record for this NIN.",
  dob_mismatch: "The date of birth does not match the NIMC record for this NIN.",
  name_and_dob_mismatch: "Neither the name nor the date of birth matches the NIMC record for this NIN.",
  dob_unreadable: "The NIMC record has no date of birth that could be read.",
  not_found: "BIA found no record for this NIN. Check the number.",
  no_dob: "No date of birth is recorded for this customer, so the NIN was not checked.",
  not_a_nin: "The ID is not an 11 digit NIN, so it was not checked.",
  provider_error: "BIA could not be reached or refused the check. Try again later.",
  too_soon: "This customer was checked in the last ten minutes. Try again later.",
};
// What happens next, in words staff can act on.
export const ninNextStep = (r: NinCheckResult): string =>
  r.outcome === "matched"
    ? r.kycStatus === "verified" ? "KYC is verified." : "KYC was not changed: an admin rejected this customer before."
    : r.kycStatus === "pending" ? "KYC stays pending. An admin decides." : "KYC was not changed.";

// The moves the API allows (bss_decide_kyc): pending to verified or rejected, and rejected to verified.
// Anything else answers 409, and only an admin may decide.
export const kycMovesFrom = (status: KycStatus): KycDecision["status"][] =>
  status === "pending" ? ["verified", "rejected"] : status === "rejected" ? ["verified"] : [];
