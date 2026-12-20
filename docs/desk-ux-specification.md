# RatelDesk UX specification

- **Date:** 2026-12-08
- **Status:** The application shell (rail, top bar, account menu, breadcrumbs, small screens) is
  approved and implemented. Most screens below are built as specified; "What is built" lists each
  one and where it differs from this document.
- **Visual rules:** [desk-design-system.md](desk-design-system.md) (direction "Signal")
- **Based on:** [desk-feature-inventory.md](desk-feature-inventory.md),
  [desk-ux-problems.md](desk-ux-problems.md)

Only features in the inventory are specified. Anything else is marked **Proposed, needs a decision**
or **Waiting on the API**.

## Decisions recorded on 2026-12-08

Given by the project lead in conversation. Each still needs writing into the place named before any
code depends on it.

| Decision | Recorded answer | Still to do |
| -------- | --------------- | ----------- |
| A SIM is sold with its matching number | Yes | Write the rule into `docs/PRODUCT_RULES.md`; decide whether the API enforces it at `POST /v1/lines` (a behaviour change, so a contract note) |
| Staff may recharge a line from the Desk | Yes, and the staff member must attach a receipt | An ADR and a contract change before any build. See "Recharge" below for what the ADR must settle |
| Visual direction "Signal" | Yes, with reservations ("kinda yes") | Done for the shared foundation. Expect changes as each screen is moved over |
| New colours for a line's state | Yes | Done. Tell staff when it ships: suspended is now the only red |
| What a recharge receipt is | A photo, a PDF, or both | Part of the recharge ADR: bss-app stores no files today, so where they are kept, who may open them and for how long must be decided first |
| Finding a SIM by its last digits | Partly agreed | Follows from the first decision: one search finds the SIM and its number together. The API still needs a way to find a SIM beyond the first 200 (contract change) |

## Application shell

```
+--------+---------------------------------------------------------------+
| stripe |  [ Find a line, customer or SIM            ] /       WAT 14:05 |
| Ratel  +---------------------------------------------------------------+
|        |  Lines > 0700 000 0100                                          |
| Daily  |  Page title                                  [ Primary action ] |
|  ...   |  -------------------------------------------------------------- |
| Money  |  content                                                        |
|  ...   |                                                                 |
| [AY] v |                                                                 |
+--------+---------------------------------------------------------------+
```

### Rail (sidebar)

- 216 px open, 56 px collapsed to icons. The choice is remembered per browser.
- The logo sits at the top under the three-colour stripe.
- Entries are grouped by the work they belong to. A group with no entry the person may see is not
  shown. An entry appears only when the person holds its permission and the screen is in the API
  (as today, `nav.ts` and `features.ts`).

| Group | Entries | Needs |
| ----- | ------- | ----- |
| Daily work | Dashboard | `read_finance` |
| | Sell SIM | `create_line` |
| | Lines | `read_lines` |
| | Customers | `read_customers` |
| Catalogue and stock | Plans & Bundles | `read_catalogue` |
| | Stock & Vouchers | `read_stock` |
| Money | Wallet | `read_finance` |
| | Reports | Waiting on the API |
| Administration | Network | `view_network` |
| | Staff & Audit | Waiting on the API |

- The current page is a white item on the navy rail, with `aria-current="page"`.

### Top bar

- **Search.** One box: "Find a line, customer or SIM". `/` focuses it. Today it searches lines only
  and goes to the Lines screen; that behaviour stays until customers and SIMs can be searched from
  one place (**Proposed, needs a decision** on whether to add a combined search operation).
- **Clock.** WAT time, as today.
- **Notifications.** Not included: the API has none.

### Account menu

At the foot of the rail: initials, name and role. Clicking opens a menu with the email, the role and
"Sign out". Signing out is never a single click on the name (UX problem 2).

### Breadcrumbs

Only where a page sits under a list: "Lines > 0700 000 0100". Top-level pages have none.

### Small screens

- Below 1024 px the rail collapses to icons. Below 768 px it becomes a menu opened by a button in the
  top bar; it closes on choosing a page, on Escape, and on a tap outside.
- Tables scroll sideways inside their frame; the page itself never does.

## Page hierarchy

Every page has the same order, so staff always know where to look:

1. Breadcrumb, if any.
2. Title, with one line of context, and the page's single primary action on the right.
3. Notices that apply to the whole page (an alert, a "not known" banner).
4. Tabs, then search and filters.
5. The content: one table, or one record.

## Screens

### What is built

On 2026-12-08, on mock data and against the test suite. None of it is checked against the live API or
used by staff yet.

| Screen | State | Differs from this document |
| ------ | ----- | -------------------------- |
| Dashboard | Built | No |
| Lines | Built | No |
| Line page | Built: header, "Renew or change plan", "Buy bundle", "More" menu, Usage, Calls and History tabs | "Recharge" is not built (needs the ADR below). The Overview tab keeps its old layout |
| Customers | Built | 10 rows a page, as before |
| Sell SIM | Step 1 form and step 2 built | Step 2 still offers "Use another number for this SIM" when the SIM's own number cannot be used: **needs a decision** (see below). The order summary does not become a bottom bar on small screens. The payment stage keeps its old layout |
| Plans & Bundles | Built: settings are their own tab; Save needs a change and a reason | The offer drawer's form is unchanged |
| Stock & Vouchers | SIMs and Numbers built | Vouchers and History unchanged |
| Wallet | Built | No |
| Network | Built | No |
| Reports, Staff & Audit | Not touched | Waiting on the API: they show mock data only |
| Sign in | Not touched | |

**Needs a decision: the fallback number in Sell SIM.** This document says step 2 "offers no
workaround". The Desk could choose any free number for a SIM before, so that choice is kept behind a
warning, not removed: taking it away changes what staff can do, and that is the project lead's call.

**Still limited by the API:** step 2 searches the free SIMs the API returns in one answer (5,000 at
most, the contract's limit). A SIM beyond that cannot be found until the API can search SIMs.

### Dashboard

- **First:** four figures in one row (two rows below 1200 px): active lines, out of data, waiting for
  KYC, top-ups today. Label, figure, one line of context. No icon tiles. No trend line while the API
  has no history for it.
- **Then:** top-ups for the last 7 days, and lines by state as a horizontal bar with its legend. A
  bar replaces the doughnut because six states with one dominant value read poorly as a ring.
- **Last:** "Lines needing attention" as a table, below the figures as it was before the redesign
  (decided by the project lead on 2026-12-08; the first draft of this document put it first).
- No greeting. The title is "Dashboard" and the date.

### Sell SIM

Four steps stay. Changes:

- **Step 2, SIM and number, is one list with a search field.** The first 20 free SIMs are listed, each
  with its matching number (decided by the project lead on 2026-12-09). Typing the last digits printed
  on the SIM (or of the number) narrows the list. Because a SIM is sold with its matching number,
  there is no second choice to make.
- If the SIM is not in stock, or its number is already in use, the step says which and why, and
  offers no workaround.
- The order summary stays on the right and becomes a bar at the bottom on small screens.
- "After you create the line" becomes the three steps of the payment stage itself, shown when the
  agent reaches it, instead of a permanent card under every step.
- **Needs the API:** a way to find a SIM that is not among the first 5,000 free ones (the most one
  answer can hold).

### Lines

| Column | Notes |
| ------ | ----- |
| Number | The link to the line page. Never wraps |
| Customer | Name only; no avatar |
| Plan | |
| State | Signal arc and word |
| Plan ends (WAT) | "14 Dec, 09:12"; the year only when it is not this year |
| Wallet | Right-aligned. **Proposed:** only if the list operation can return it; otherwise left out |
| Actions | One "..." menu per row, named "Actions for 0700 000 0100": View, Suspend or Reinstate |

- IMSI and ICCID leave the table. They are on the line page, and search still finds a line by them.
- Tabs by state with counts; search; 25 rows per page. All of it in the address bar, as today.
- No sorting or bulk actions: the API offers neither.

### Line page

- Header: number, state, customer (a link), plan, and the actions the person may take.
- Actions, in this order: "Renew or change plan", "Buy bundle", "Recharge" (when it exists), then a "More" menu
  holding Suspend or Reinstate, and Terminate for admins. Destructive actions are never the most
  prominent button.
- "Renew or change plan" and "Buy bundle" use the existing purchase operation and take the price from the
  wallet; the dialog shows the wallet balance, the price with VAT and the balance after.
- "Renew or change plan" lists the plans on sale with the line's own plan chosen. Choosing another plan
  moves the line to it first, then buys it; "Change plan only" moves the line and buys nothing. A line
  whose plan is retired must choose a plan that is still sold.
- Tabs stay: Overview, Usage, Calls, History.
- Overview keeps its three parts (allowance, data per day, line profile and network check).
- The "Top-Up" button that opens the read-only Wallet page is removed.

### Customers

- Table: name, phone, email, lines, KYC status. The name is the control that opens the drawer, so it
  works with a keyboard.
- Drawer: details, lines, identity check. Verify and Reject (admins) each ask for a confirmation.

### Plans & Bundles

- Two tables, as today. Create and retire stay in a drawer and a confirmation.
- "Airtime, calls and texts" settings move to their own tab on this page, so a long form does not
  sit under two tables. Fields keep their hints; "Save" is enabled only when something changed and a
  reason is given.

### Stock & Vouchers

- Tabs stay: SIMs, Numbers, Vouchers (History: waiting on the API).
- SIMs: the three counts become one line of text above the batches table; the import area stays.
- Numbers: the inventory table first, "Add numbers" as the page's primary action opening a drawer.
- Vouchers: unchanged in behaviour; each step keeps its confirmation and reason.

### Wallet

- Ledger table: naira first, right-aligned, with the sign; kobo in the row's detail for auditors.
- The three figures become one line above the table.
- "Find a line wallet" stays and opens that line's wallet card.

### Network

- Read only, as today. Figures in a row of four, two below 1440 px. eNBs as a table.
- Service names use the same type as everything else, with tabular figures; no monospace.

### Screens that are not designed here

| Asked for | Why not |
| --------- | ------- |
| Invoices and billing | Ratelplus is prepaid: there are wallets and a ledger, no invoices. Not in the Desk or the API |
| Support or service requests | Not in the Desk or the API |
| Reports | Built on mock data; waiting on the API |
| Staff and audit (user management) | Built on mock data; waiting on the API |
| Notifications | Not in the API |
| Date-range selection | Only the line Usage and Calls tabs take a range today; they keep their presets (7, 14, 30 days) |
| Sorting, bulk actions | The list operations offer neither |

## Recharge (proposed, needs an ADR and a contract change)

The decision is yes, with a receipt attached. Before it is built, an ADR must settle:

| Question | Why it matters |
| -------- | -------------- |
| Where receipt files are kept (decided 2026-12-08: a receipt is a photo, a PDF, or both) | bss-app stores no files today. Bank receipts carry account details and names, so storage, access, retention, size and type limits, and a check that the file is what it claims to be all need rules |
| Is a typed reference required as well as the file | A file cannot be searched or compared; a reference can |
| Is a receipt reference unique | Stops one receipt being used for two credits |
| Who checks that the money arrived | A receipt shows a claim, not a payment. Someone must match credits to the bank statement or the till |
| Limits | Per credit and per staff member per day; a second person above a threshold |
| Who may do it | A new permission; not every role that can read money |
| How it shows in the ledger | Its own entry kind, with the staff member and the receipt reference; corrections stay new entries |

Screen, once decided: "Recharge" on the line page opens a dialog with the amount, the receipt
reference, the attachment, the balance before and after, and a confirmation naming the line. The
credit is safe to repeat (one key per action), like every other change.

## Data presentation standards

| Pattern | Standard |
| ------- | -------- |
| Tables | 40 px rows; header stays in view; numbers right-aligned with tabular figures; nothing wraps inside a number, date or identifier; the table scrolls inside its frame |
| Search | Filters after 2 characters, 250 ms after typing stops; a clear button; the term stays in the address bar |
| Filters | State tabs with counts. No filter panel until a screen has more than one filter |
| Pagination | "1 to 25 of 137", Previous, Next. Same on every screen |
| Row actions | One "..." menu named for its row. A single safe action may be a plain link in the first column |
| Status | A word always; the arc for line state only |
| Drawers | To look at or edit one record from a list |
| Confirmation | For every change of state. Names the record, says what happens next (for example that the phone picks a change up at its next attach), asks for the reason the API requires |
| Empty | Why it is empty and what to do: "No lines match "0803". Clear the search." |
| Loading | Skeleton rows in the table's shape; the header and tabs stay put |
| Error | What failed and "Try again". One failed part never blanks the page |
| Success | A toast naming what was done: "Line 0700 000 0100 suspended" |
| Not known | The words "Not known" or "Not checked", never a zero or a dash alone |

## Interaction standards

- **Forms.** Labels above fields. A field is checked when the person leaves it and again on submit.
  The error sits under its field and says how to fix it. On submit with errors, focus goes to the
  first one. The submit button says what it does ("Create line"), never "Submit".
- **Keyboard.** Everything works with Tab, Enter, Space and Escape. `/` focuses search. Focus is
  always visible. Closing a drawer or dialog returns focus to what opened it.
- **Dialogs and drawers.** Native `<dialog>`. Only one open at a time.
- **Toasts.** For results only, never for errors that need a decision.
- **Timing.** Anything over 300 ms shows it is working. Nothing blocks the whole page.
- **Motion.** As in the design system: only in answer to an action, and off with
  `prefers-reduced-motion`.
- **Sign-out and session end.** When the session ends, the sign-in page says so and returns the
  person to where they were, as today.

## Order of work

This specification does not change the order in
[desk-frontend-improvement-roadmap.md](desk-frontend-improvement-roadmap.md): fix what blocks daily
work, build the shared components, then apply the visual system screen by screen.
