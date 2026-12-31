# RatelDesk frontend improvement roadmap

- **Date:** 2026-12-08
- **Status:** proposal. Nothing here is started. The project lead decides what is done and when.
- **Based on:** [desk-frontend-audit.md](desk-frontend-audit.md),
  [desk-ux-problems.md](desk-ux-problems.md),
  [desk-feature-inventory.md](desk-feature-inventory.md)

## Principles

- **Improve in place.** Same stack, same folder per screen, same API helper. No rewrite, no new
  framework, no UI kit unless the project lead approves the dependency.
- **The contract decides.** No screen calls an operation that is not in `contracts/openapi.yaml`.
  Where the Desk needs one, the gap is written down as a decision, not worked around.
- **Nothing invented.** A figure the API does not have stays "not known".
- **Small PRs.** One problem or one screen per PR, each with its tests and a browser check at
  1280 px.
- **Keep the identity.** Navy, the three-colour stripe, Inter. The work is density, consistency and
  the missing states, not a new look.

## Decisions needed from the project lead

| # | Decision | Why it is needed | Options |
| - | -------- | ---------------- | ------- |
| D1 | How an agent finds a SIM in a large stock | The API returns the lowest 200 free SIMs and has no search | (a) add a search by the last digits of the ICCID or IMSI to `/v1/stock/sims` (contract change); (b) keep the list and raise the limit, which only delays the problem |
| D2 | Whether staff may recharge a line from the Desk, and how | No operation exists. It moves money, so it needs rules before code | (a) staff enter a recharge card's PIN for a line: the money still comes from a sold card, so the ledger and stock rules stay as they are; (b) staff credit cash taken at the counter: needs limits, a till or float per agent, daily reconciliation and an ADR; (c) not from the Desk: remove the buttons |
| D3 | Which screens the Desk must work on | There is no layout below about 1100 px | Desktop and laptop only; or tablets too; or phones too |
| D4 | Tailwind | Installed, imported, almost unused | Remove it; or adopt it for new shared components |
| D5 | Deleting leftovers | `src/App.css`, `lines/SuspendDialog.tsx`, the old `web/desk/README.md` text | Approve the deletions and a rewritten README |
| D6 | Whether a SIM and its number are sold as a pair | If each SIM is meant to go with one number, the picker should offer that number when the SIM is chosen | Yes, always; yes, as a suggestion; no |

**Security and data-integrity notes on D2.** Option (a) must keep the guessing limit per line, never
log a PIN, and record which staff member loaded the card. Option (b) lets a staff member create
wallet balance, so it needs a second person or a limit, and a report that ties credits to cash.
Neither should be built before the decision is written down.

## Phase 1: fix what blocks daily work

No visual redesign. Each item is one small PR.

| Item | Problem | API change | Size |
| ---- | ------- | ---------- | ---- |
| 1.1 Account menu with "Sign out" inside it | UX 2 | None | Small |
| 1.2 Number picker in Sell SIM: type to search, using `/v1/stock/numbers/inventory` | UX 1 | None | Medium |
| 1.3 SIM picker in Sell SIM: type the last digits | UX 1 | Yes, after D1 | Medium |
| 1.4 Dashboard and Network cards fit 1280 px | UX 4 | None | Small |
| 1.5 Lines and Staff tables: no wrapping in numbers and dates; fewer wide columns | UX 4 | None | Medium |
| 1.6 "Top-Up" buttons: rename or remove until D2; add "Renew plan" and "Buy bundle" on the line page with the existing purchase operation | UX 3 | None for renew and bundle | Medium |
| 1.7 Recharge from the Desk | UX 3 | Yes, after D2 | Large |

Done when: an agent can sell any SIM and any number in stock, cannot sign out by accident, sees
every card and row whole on a 1280 px laptop, and no button promises something the Desk cannot do.

## Phase 2: one set of shared parts

Build each part once from the best existing version, then move screens onto it one at a time. No
screen changes behaviour in this phase.

| Part | Taken from | Replaces |
| ---- | ---------- | -------- |
| Theme variables for the missing colours and spacing | `theme.css` | 68 hand-written colour values, 80 inline styles |
| One `:focus-visible` ring | New, in `theme.css` | Per-screen `outline: none` (UX 5) |
| `DataTable` with a scrolling body, row action names, empty and loading rows | Lines, Customers | Five table layouts (UX 6, 7) |
| `Pagination` | Lines | Two different pagers |
| `Tabs`, `SearchBox` | Lines, Stock | Per-screen copies |
| `Drawer`, `ConfirmDialog` on native `<dialog>` | Plans, Lines | Three drawers and a menu with hand-rolled Escape handling |
| `EmptyState`, `ErrorNote` | Stock, Line page | Per-screen wording |
| State labels in one table | `ui.tsx` | Raw `out_of_data` (UX 8) |

Done when: every screen uses the shared parts, and the per-screen CSS files hold layout only.

## Phase 3: density and layout

- A table density that shows about 15 rows on a 1366 x 768 laptop.
- Dashboard order: what needs attention first, then counts, then charts sized to their cards.
- Wallet: naira first.
- After D3: a collapsing sidebar and card-scrolling tables for tablets, if they are in scope.

## Phase 4: checks that keep it fixed

- A browser check in CI that opens each screen on mock data at 1280 px and fails on sideways
  overflow, console errors, unnamed controls and focus that cannot be seen. This adds a development
  dependency (Playwright), so it needs approval.
- A short "how to add a screen" section in `web/desk/README.md`: which shared parts to use, where the
  mock, real and contract files go.

## Phase 5: visual refinement

Only after phases 1 to 3. Typography scale, spacing rhythm and chart styling, reviewed against the
real screens, not a template. No new brand colours.

## Waiting on the API, not on the frontend

These screens are built and hidden; they appear when their operations are in the contract:

- Reports (`/v1/reports/*`): waits for the decision on how the network's total reaches the app.
- Staff & Audit (`/v1/staff`, `/v1/audit`).
- Stock history (`/v1/stock/history`).

Also noted in code as open: a state filter on the stock lists, a retired plan's speeds on the line
page, staff names instead of `staff:<id>`, trend history for the dashboard cards.

## What this roadmap does not include

- Customer-facing pages (RatelPay is separate).
- Any change to roles or permissions.
- Any backend change beyond the decisions listed above.
