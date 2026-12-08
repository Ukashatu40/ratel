# RatelDesk frontend audit

- **Date:** 2026-12-08
- **Scope:** `web/desk` at commit `07567cf`. Read-only audit: no code was changed.
- **Companion documents:** [desk-ux-problems.md](desk-ux-problems.md),
  [desk-feature-inventory.md](desk-feature-inventory.md),
  [desk-frontend-improvement-roadmap.md](desk-frontend-improvement-roadmap.md)

## How this audit was done

- Read the source of every screen, the shared components, the API helper, the sign-in and permission
  code, and the tests.
- Compared every path the Desk calls with `contracts/openapi.yaml`.
- Ran the Desk on its mock data (`VITE_USE_MOCK=true`) and opened all 11 screens in Chromium as a
  Super Admin, at 1280 px and 375 px wide. For each screen: a full-page screenshot, console errors,
  sideways overflow, unnamed or same-named controls, and a Tab walk for visible focus.
- Walked the Sell SIM journey to the SIM and number step, and clicked the account button.
- Ran the Desk tests: 15 files, 122 tests, all passing.

**Not verified:** the real API (only mock data was used), the Customer Care, Network Operations and
Auditor roles in a browser (their rules were read in code and in `tests/roles.test.tsx`), a screen
reader, and any browser other than Chromium.

## What RatelDesk is

An internal, staff-only workspace for Ratelplus. Staff sign in with a staff session cookie
(`POST /v1/auth/login`). There is no customer-facing part: customers use RatelPay, SMS to 555 and
USSD.

Who uses it, from the API's roles (ADR 0014, `services/app/bss_lines/domain/staff.py`):

| Role (label on screen) | What they do in the Desk |
| ---------------------- | ------------------------ |
| Customer Care (`agent`) | Register customers, sell SIMs, activate, suspend and reinstate lines; read customers, lines, plans, stock and money |
| Super Admin (`admin`) | Everything an agent does, plus: verify identity (KYC), terminate lines, manage plans, vouchers and stock, see the network page |
| Network Operations (`noc`) | Read lines and plans, see the network page. No customers' identities, money or stock |
| Auditor (`auditor`) | Read every record, change none |

The most frequent task is selling a SIM at the counter, then looking a line up to answer a customer.
The sensitive actions are: suspend, reinstate and terminate a line; verify or reject an identity;
create or retire a plan; print, advance and lock voucher batches; add stock; change airtime and call
settings. Each of these already asks for a reason or a confirmation, and each is checked again by
the API.

## Architecture

| Area | What is there | Assessment |
| ---- | ------------- | ---------- |
| Stack | React 19.2, React Router 8, TanStack Query 5, TypeScript 6 (strict), Vite 8, Vitest 5, oxlint | Current and small. No reason to replace any of it |
| Size | About 8,000 lines in `src` (TypeScript and CSS) | Small enough to improve in place |
| Structure | One folder per screen under `src/screens/`, each with `api.ts` (mock or real), `realApi.ts`, `contract.ts` (wire shapes to screen shapes), `mock.ts`, `types.ts` | Consistent and easy to follow. Keep it |
| Routing | `src/App.tsx`: one route per screen, each wrapped in a permission guard, so typing an address does not get round the menu | Good |
| Data | TanStack Query per screen; state-changing calls send an `Idempotency-Key`; a 401 anywhere returns to sign-in (`src/lib/api.ts`) | Good |
| State | Local `useState` plus the URL for tabs, search and pages on most list screens | Good. No global store, and none is needed |
| Permissions | The list the API sends with `/v1/auth/me` decides what shows (`src/lib/permissions.ts`); the API checks again | Good |
| Shared components | `src/components/ui.tsx` has only `Badge`, `StateBadge`, `KycBadge` and `Icon`. Charts are hand-drawn SVG in `components/charts/charts.tsx` | **Thin.** Tables, drawers, dialogs, tabs, search boxes, pagination and empty states are rebuilt in each screen |
| Styling | Hand-written CSS: `src/styles/theme.css` (13 variables, `.btn`, `.card`, `.input`, `.badge`, `.data-table`) plus one CSS file per screen | **Drifting.** 68 distinct colour values against 13 variables, and 80 inline `style={{}}` uses |
| Tailwind | Installed and imported (`src/index.css`), but the screens use almost no utility classes | Carried without being used. Decide: use it or remove it |
| Tests | 122 tests: journeys per screen, role rules, and contract fixtures shared with the backend (`tests/fixtures/contract`) | Good coverage of behaviour. Nothing checks layout or accessibility |
| Mock mode | Every screen runs on fixture data with `VITE_USE_MOCK=true` | Useful for design work and demos |

**Conclusion on architecture:** sound. The problems are in the presentation layer, not the structure.
A rewrite or a new framework would cost more than it gives.

## Contract coverage

Every call the Desk makes was compared with the contract.

- **In the contract and used:** sign-in, dashboard, customers and KYC, lines and care actions, line
  allowance, usage, calls, network check, wallet, ledger, plans and catalogue, voucher batches and
  cards, SIM and number stock, the network page.
- **Called by the Desk but not in the contract** (so the screens are hidden against the real API,
  `src/lib/features.ts`): `/v1/reports/overview`, `/v1/reports/reconciliation`, `/v1/staff`,
  `/v1/audit`, `/v1/stock/history`.
- **In the contract but not used where it would help:** `/v1/stock/numbers/inventory` supports
  search and paging, but the Sell SIM journey uses `/v1/stock/numbers?limit=200` with no search.
  `/v1/lines/{line_id}/purchases` is used only during a first sale, so a plan cannot be renewed for
  an existing line from the Desk.

## Findings, by severity

Details and evidence for each are in [desk-ux-problems.md](desk-ux-problems.md).

**High: blocks or risks daily work**

1. Sell SIM offers only the first 200 free SIMs and the first 200 free numbers, in plain dropdowns
   with no search.
2. The account button signs the person out on one click, with no menu and no confirmation.
3. "Top-Up" appears in two places and does nothing: there is no way to recharge a line or renew a
   plan for an existing line from the Desk.
4. At a common laptop width (1280 px) the Dashboard and Network cards run off the screen, and the
   Lines and Staff tables wrap into rows about 140 px tall.

**Medium: slows people down or excludes some**

5. Keyboard focus is invisible on the search boxes of six screens.
6. Customer rows open only with a mouse.
7. Row buttons share one name ("View", "Edit", "Actions"), so a screen reader cannot tell rows apart.
8. Raw state names (`out_of_data`) show on the Dashboard and Lines, and friendly names elsewhere.
9. No layout below about 1100 px: the sidebar keeps its width and every screen scrolls sideways.
10. The shared component set is too small, so the same pattern looks and behaves differently per
    screen.

**Low: polish and upkeep**

11. Dashboard: the top-ups chart is small inside a tall card; legend labels touch their numbers.
12. The Wallet ledger shows kobo first and naira in brackets.
13. Colours and spacing are written by hand per screen instead of from the theme.
14. Leftovers: `src/App.css` (an unused template file), `src/screens/lines/SuspendDialog.tsx`
    (marked for deletion, nothing imports it), and `web/desk/README.md`, which still describes a
    mock sign-in and a zip install that no longer apply.
15. The line page has no `<h1>` when the line is not found; the logo image has no width or height.

## What is already good and should be kept

- One clear visual identity: navy header, the three-colour stripe, amber avatar, Inter type.
- Honest screens: a figure the API does not have is shown as "not known", never invented (network
  check, allowance, trends).
- Sensitive actions ask for a reason and are safe to repeat.
- Loading, error and "try again" states exist on most screens.
- The mock and real API are swapped in three files per screen and nowhere else.

## Recommended strategy

Improve in place, in small reviewed PRs, in this order:

1. Fix the four high findings (no visual redesign needed).
2. Build a small shared component set from what the screens already have, then move screens onto it
   one at a time.
3. Fix density and layout at laptop width, then decide whether tablets and phones are in scope.
4. Only then consider visual refinement.

The order, the size of each step and the decisions needed are in
[desk-frontend-improvement-roadmap.md](desk-frontend-improvement-roadmap.md).
