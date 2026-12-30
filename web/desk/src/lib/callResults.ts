// How a call ended, in the same words on a line's Calls tab and on the Network page. The set is the call record
// agreement's proposal (docs/call-record-agreement.md, section 11). TODO(PRD): decision 8 may change it.
export type EndReason = "completed" | "cancelled" | "declined" | "not_answered" | "unavailable" | "failed";
type Result = { label: string; tone: "green" | "grey" | "amber" | "red" };

export const CALL_RESULT: Record<EndReason, Result> = {
  completed: { label: "Answered", tone: "green" },
  cancelled: { label: "Caller hung up before it was answered", tone: "grey" },
  declined: { label: "Declined", tone: "grey" },
  not_answered: { label: "Not answered (busy or no reply)", tone: "amber" },
  unavailable: { label: "Could not be reached", tone: "amber" },
  failed: { label: "Failed", tone: "red" },
};
export const END_REASONS = Object.keys(CALL_RESULT) as EndReason[];
export const callResult = (reason: string): Result => CALL_RESULT[reason as EndReason] ?? { label: reason, tone: "grey" };
