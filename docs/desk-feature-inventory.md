# RatelDesk feature inventory

- **Date:** 2026-12-08
- **Scope:** `web/desk` at commit `07567cf`, checked against `contracts/openapi.yaml`.
- **Summary and method:** [desk-frontend-audit.md](desk-frontend-audit.md)

Status words used below:

- **Verified:** in the code, in the contract, and seen working on mock data in a browser or covered
  by a passing test. The real API was not exercised in this audit.
- **Partial:** part of it works; the gap is stated.
- **Mock only:** the screen exists but calls operations that are not in the contract, so it is
  hidden against the real API (`src/lib/features.ts`).
- **Missing:** not in the Desk. Listed only when the Desk itself points at it (a button, a note or a
  `TODO`), never because other products have it.
- **Proposed:** an improvement suggested by this audit. None is a requirement until the project lead
  decides.

## Sign-in and session

| Feature | Status | Notes |
| ------- | ------ | ----- |
| Sign in with email and password (staff session cookie) | Verified | `src/lib/auth.tsx`, `tests/sign-in.test.tsx` |
| Return to the page asked for after sign-in | Verified | `LoginRoute`, `RequireAuth` |
| Session end (401) returns to sign-in | Verified | `setUnauthorizedHandler` in `src/lib/api.ts` |
| Sign out | Partial | Works, but fires on one click of the account button with no menu |
| Menu and addresses limited by permission | Verified | `nav.ts`, `RequirePermission`, `tests/roles.test.tsx` |
| Account menu (name, role, sign out) | Proposed | |

## Dashboard (`/`, needs `read_finance`)

| Feature | Status | Notes |
| ------- | ------ | ----- |
| Counts: active lines, out of data, waiting for KYC | Verified | `GET /v1/dashboard` |
| Top-ups today and the last 7 days | Verified | |
| Trend lines on the cards | Partial | The API keeps no history for them (`TODO(PRD)`), so the real dashboard shows none |
| Lines by state | Verified | |
| Lines needing attention, with filters | Verified | |
| Cards and chart fit a 1280 px screen | Partial | The fourth card is cut off |

## Sell SIM (`/sales/activate`, needs `create_line`)

| Feature | Status | Notes |
| ------- | ------ | ----- |
| Find a customer by name or phone | Verified | |
| Register a new customer | Verified | `id_type` is NIN only and the address is free text until decided (`TODO(PRD)`) |
| Choose a free SIM | Partial | First 200 by ICCID only, no search |
| Choose a free number | Partial | First 200 only, no search |
| Choose a plan on sale, with VAT shown | Verified | `sell-sim/pricing.ts` |
| Create the line | Verified | `POST /v1/lines`, safe to repeat |
| Customer tops up on RatelPay; staff see the wallet fill | Verified | `CollectPayment.tsx`; how a first plan is paid at the counter is `TODO(PRD)` |
| Buy the plan from the wallet, then activate | Verified | `POST /v1/lines/{id}/purchases`, `/activate` |
| Continue a sale that stopped before activation | Verified | `line-detail/ContinueSale.tsx` |
| Searchable SIM and number pickers | Proposed | Numbers need no API change; SIMs do |

## Lines (`/lines`, needs `read_lines`)

| Feature | Status | Notes |
| ------- | ------ | ----- |
| Search by name, number, ICCID or IMSI; tabs per state with counts; pages | Verified | Kept in the address bar |
| Header search goes to Lines | Verified | |
| Suspend and reinstate with a reason | Verified | `CareDialog.tsx`, needs `suspend_line` |
| "Top-Up" in the row menu | Partial | Opens the line page only; the `action=topup` it sends is never read |
| Table readable at 1280 px | Partial | Numbers and dates wrap onto four and five lines |

## Line page (`/lines/:lineId`)

| Feature | Status | Notes |
| ------- | ------ | ----- |
| Overview: data allowance and buckets, data used per day | Verified | `GET /v1/lines/{id}/allowance`, `/usage` |
| Overview: RatelLink's view and the network check | Verified | `GET /v1/lines/{id}/network`; "Not checked" when RatelLink does not answer |
| Usage tab, Calls tab, History tab | Verified | |
| Suspend, reinstate, terminate (admin) with a reason | Verified | |
| "Top-Up" button | Partial | Opens the read-only Wallet page |
| Speeds of a retired plan | Partial | `/v1/plans` lists plans on sale only, so a retired plan shows no speeds (`TODO(contract)`) |
| Renew a plan or buy a bundle for an existing line | Missing | The operation exists in the contract; the Desk uses it only in a first sale |
| Recharge a line's wallet | Missing | No operation in the contract. See the roadmap, decision D2 |

## Customers (`/customers`, needs `read_customers`)

| Feature | Status | Notes |
| ------- | ------ | ----- |
| Search; tabs by KYC status; pages | Verified | |
| Customer drawer: details and lines | Verified | |
| Verify or reject an identity (admin) | Verified | `POST /v1/customers/{id}/kyc` |
| Who made a change shown by name | Partial | Shown as `staff:<id>` (`TODO(contract)`) |
| Open a customer with the keyboard | Partial | Rows respond to a mouse only |

## Plans & Bundles (`/plans`, needs `read_catalogue`)

| Feature | Status | Notes |
| ------- | ------ | ----- |
| List plans and bundles | Verified | |
| Create a plan or a bundle; retire one (admin) | Verified | `OfferDrawer.tsx`, `Dialogs.tsx` |
| Airtime, call and text settings with a reason (admin) | Verified | `PUT /v1/catalogue/settings` |
| Audit trail of catalogue changes | Verified | `GET /v1/catalogue/audit` |

## Stock & Vouchers (`/inventory`, needs `read_stock`)

| Feature | Status | Notes |
| ------- | ------ | ----- |
| SIM counts and recent batches | Verified | |
| Import a SIM batch file: ICCID, IMSI and batch only (admin) | Verified | A key column is refused |
| Number inventory: search, tabs by state, pages | Verified | |
| Add numbers: one, a range or a list (admin) | Verified | Own ranges only; up to 10,000 at a time |
| Voucher batches: request, approve, print, stock, sell, lock | Verified | `VouchersTab.tsx` |
| Look a card up and lock it | Verified | The card number travels in the request body, never the address |
| History tab | Mock only | `/v1/stock/history` is not in the contract |
| Remove or quarantine a number or a SIM | Missing | No operation in the contract; states exist (`quarantined`, `retired`) |

## Wallet (`/finance/wallet`, needs `read_finance`)

| Feature | Status | Notes |
| ------- | ------ | ----- |
| Totals: sum of wallets, wallets with a balance, entries today | Verified | |
| Ledger with tabs by kind and pages | Verified | Read only; the ledger is append-only |
| Find one line's wallet | Verified | |
| Daily balance history | Partial | The API keeps none (`TODO(PRD)`) |
| Staff top-up | Missing | The card says "Staff top-ups are not available yet" |

## Reports (`/finance/reports`)

| Feature | Status | Notes |
| ------- | ------ | ----- |
| Overview and reconciliation with the network's counters | Mock only | `/v1/reports/*` is not in the contract; waits for a decision on how the network's total reaches the app |

## Staff & Audit (`/admin/audit`)

| Feature | Status | Notes |
| ------- | ------ | ----- |
| Staff list, add, edit | Mock only | `/v1/staff` is not in the contract; done with `staff_cli` on bss-app |
| Audit log | Mock only | `/v1/audit` is not in the contract; a line's History tab shows who changed it |
| Menu entry needs `read_finance` | Partial | Likely the wrong permission for staff administration; to settle when the operations exist |

## Network (`/network`, needs `view_network`)

| Feature | Status | Notes |
| ------- | ------ | ----- |
| eNBs, phones attached, VoLTE, calls in progress; services per VM | Verified | Read only, refreshes every 15 seconds |
| A VM that stopped reporting shown as silent, its numbers as unknown | Verified | |
| Cards fit a 1280 px screen | Partial | The fourth card is cut off |

## Call records (`/calls`, needs `read_calls`)

| Feature | Status | Notes |
| ------- | ------ | ----- |
| Carriers side by side for chosen days: calls, answered share, talk time, average call, rated total, most frequent failure | Built, not yet tried on production | [ADR 0023](adr/0023-call-records-with-their-carrier-cost-and-an-export.md). Choosing a carrier narrows the list below it |
| Every call with its carrier, each carrier's own code, talk time, rated cost and what was charged | Built, not yet tried on production | Whole Lagos days, 92 at a time; quick ranges and two date fields |
| Filters: direction, result, a number by its end or its start | Built, not yet tried on production | A number being looked for stays out of the address bar |
| Export to CSV with a reason: the days on the page, or one day chosen in the dialog | Built, not yet tried on production | Shown to the auditor role only (`export_calls`); each export is in the audit log |
| On a phone the carrier comparison becomes one block per carrier | Built | The list of calls scrolls sideways, like every other table |

## Across the whole Desk

| Feature | Status | Notes |
| ------- | ------ | ----- |
| Loading and error states with "Try again" | Verified | On the screens visited |
| Sensitive actions ask for a reason; safe to repeat | Verified | |
| Visible keyboard focus everywhere | Partial | Missing on search boxes |
| Layout for tablets and phones | Missing | See the roadmap, decision D3 |
| Shared components for tables, drawers, dialogs, tabs | Proposed | |
