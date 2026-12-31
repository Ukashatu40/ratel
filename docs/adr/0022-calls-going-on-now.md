# ADR 0022: the NOC sees the calls going on now

- **Status:** Accepted (project lead, 2026-12-31). Needs a lab run.
- **Date:** 2026-12-31
- **Deciders:** the project lead
- **Related:** [ADR 0021](0021-the-noc-sees-every-call.md) (finished calls), [call-record-agreement.md](../call-record-agreement.md), [noc-calls.md](../runbooks/noc-calls.md), `contracts/openapi.yaml` (`PUT /v1/calls`, `/v1/network/calls/live`)

## Context

ADR 0021 shows finished calls. The NOC also wants the concurrent calls: who is on a call now, and how
many at once. The Network tab had one number, the P-CSCF's `dialog_ng:active`. Both legs of a call
between two of our phones pass the P-CSCF, so by its configuration that number may count such a call
twice (not measured). It has no history.

The call agent on the voice VM already keeps every answered call that has not ended, once per Call-ID.

## Decision

- **The agent sends that list every minute** (`PUT /v1/calls`), after the finished calls. Each list
  replaces the last one. It is never spooled: an old list is worth nothing.
- **RatelBSS keeps only the last list** (`live_call`, and `live_call_report` for when it came). No
  history is kept in it.
- **A Live calls tab** for `read_calls` (admins, `noc`): how many calls now, by type, and each one with
  both numbers and how long it has lasted. The Network tab's "Calls in progress" uses the same number.
- **After 3 minutes without a list the page says it does not know.** It never shows zero or the old list.
- **The most at once** in each part of the period, and by type, is worked out from the finished calls'
  answer and hang-up times plus the live ones. So it covers past calls too.
- Only talking counts. A ringing phone is not in the agent's list and is not counted anywhere here.

## Alternatives considered

| Option | Why not (or why it came second) |
| ------ | ------------------------------- |
| Show the number only | Safer: no numbers of live calls. The project lead chose the list too, to trace a call while it lasts. |
| Read the P-CSCF's dialogs (`kamcmd`) | Would show ringing calls and be seconds old, but counts legs, and is another command to allow on the voice VM. |
| Store a count every minute | Misses the peaks between two samples, and starts from today. |
| A new path for the list | nginx admits the voice VM on exactly `/v1/calls`, so the same path needs no nginx change. |

## Consequences

- **A stolen NOC or admin password now also shows who is talking to whom at this moment.** The limits
  are those of ADR 0021: no export, 200 calls shown, no numbers in the logs, the sign-in lockout.
  Reading the page is not recorded in the audit log.
- The list is up to about 70 seconds old, and a shorter call may never be in it. It is still in the
  finished calls and in the most at once.
- A call whose hang-up was never recorded stays in the list, and in the count, until the agent drops it
  after six hours. The page says so, and marks a call longer than 2 hours "May be over".
- When the voice VM is silent its last list stays in the database, unseen, until the next one.
- "Most at once" is what was carried, not what the carrier allows. TODO(network lead): how many calls at
  once the carrier trunk takes, so the page can show how near we are.
- Migration `5d20c7e9ab14` adds two empty tables. bss-app goes first; if the agent went first, its list is
  refused (405) and the finished calls are still delivered.
