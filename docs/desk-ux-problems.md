# RatelDesk UX problems

- **Date:** 2026-12-08
- **Scope:** `web/desk` at commit `07567cf`, seen in Chromium on mock data at 1280 px and 375 px.
- **Summary and method:** [desk-frontend-audit.md](desk-frontend-audit.md)

Each problem says who it affects, the evidence, and the smallest fix. Problems are ordered by their
effect on real work, not by how easy they are to fix.

## High

### 1. Sell SIM: the SIM and number pickers stop at 200 and cannot be searched

- **Who:** every agent selling a SIM, as soon as stock is larger than 200.
- **Evidence:** `src/screens/sell-sim/realApi.ts` asks for `/v1/stock/sims?limit=200` and
  `/v1/stock/numbers?limit=200`. The API returns the lowest 200 in order.
  `src/screens/sell-sim/SimNumberStep.tsx` shows them in two plain `<select>` lists. Nothing says the
  list is cut.
- **Effect:** an agent holding a SIM that is not among the lowest 200 ICCIDs cannot sell it. A
  customer cannot be given a number outside the lowest 200. Finding one 19-digit ICCID in a list of
  200 by eye invites picking the wrong SIM.
- **Fix:** a type-to-search picker for each. For numbers this needs no API change:
  `/v1/stock/numbers/inventory` already searches and pages. For SIMs the API has no search, so it
  needs a contract change (see the roadmap, decision D1).

### 2. The account button signs out at once

- **Who:** everyone. Clicking your own name is a natural thing to do.
- **Evidence:** `src/components/layout/AppShell.tsx:38`: the name and role is one button whose click
  calls `signOut()`. Confirmed in the browser: one click returns to `/login`. Unsaved work in an open
  form is lost.
- **Fix:** a small menu that shows the name, email and role, with "Sign out" as an item.

### 3. "Top-Up" is offered twice and does nothing

- **Who:** agents asked by a customer at the counter to recharge or renew.
- **Evidence:**
  - Lines, row menu (`src/screens/lines/RowMenu.tsx:31`): "Top-Up" links to
    `/lines/{id}?action=topup`. The line page never reads `action`, so it only opens the line.
  - Line page header (`LineDetailScreen.tsx`): "Top-Up" opens the Wallet page for that line, whose
    card says "Staff top-ups are not available yet" (`wallet/LineWalletCard.tsx:29`).
  - A plan or bundle can be bought for a line only during its first sale (`CollectPayment`), not for
    a line that is already active, out of data or expired.
- **Effect:** the Desk cannot recharge a line or renew its plan. The buttons promise both.
- **Fix:** two separate things. Renewing a plan or buying a bundle from the wallet needs no API
  change (`/v1/lines/{line_id}/purchases` exists). Adding money to a wallet from the Desk has no
  operation in the contract and is a product decision (roadmap, decision D2). Until then, rename or
  remove the two buttons.

### 4. Laptop width: cards run off the screen and tables wrap badly

- **Who:** anyone on a 1280 to 1366 px laptop, the most common office screen.
- **Evidence at 1280 px:**
  - Dashboard: the fourth card ("Top-ups Today") is cut off; the page scrolls sideways by 148 px.
    Network: the same, by 56 px. Cause: `.dash__kpis{grid-template-columns:repeat(4,1fr)}` lets a
    card grow to its content.
  - Card titles break one word per line ("Out / of / Data / Lines").
  - Lines: phone numbers wrap onto four lines, dates onto five, and "Actions" onto two. Ten rows
    take about 1,400 px. Full IMSI and ICCID columns take the width.
  - Staff: the table is 39 px wider than its card, so the Edit buttons sit outside it.
- **Fix:** `minmax(0,1fr)` columns with two columns below about 1400 px; no wrapping inside numbers
  and dates; show IMSI and ICCID on the line page and in search, not as two wide columns; let a wide
  table scroll inside its card.

## Medium

### 5. Keyboard focus cannot be seen on search boxes

- **Who:** keyboard users; anyone tabbing through a form.
- **Evidence:** `outline: none` with nothing in its place on the search inputs of Lines, Customers,
  Wallet, Staff, Plans and Stock, and only a border colour change on the header search. The Tab walk
  reported no visible focus on them. There is no shared `:focus-visible` rule in the theme.
- **Fix:** one `:focus-visible` ring in `theme.css`; remove the per-screen `outline: none`.

### 6. Customer rows open only with a mouse

- **Evidence:** in Customers the `<tr>` has the click handler; it cannot be reached with Tab.
- **Fix:** make the customer's name a button or link that opens the drawer.

### 7. Row controls share a name

- **Evidence:** ten "Actions" on Lines, five "Edit" on Staff, three "View" on the Dashboard, page
  buttons named "1".
- **Effect:** a screen reader announces the same word for every row.
- **Fix:** accessible names that say which row: "Actions for 0700 000 0100".

### 8. State names are inconsistent

- **Evidence:** `StateBadge` prints the API's value (`active`, `out_of_data`) on the Dashboard and
  Lines, while tabs and other badges say "Out of Data" and "Pending KYC".
- **Fix:** one table of state labels, used by `StateBadge`.

### 9. No layout below about 1100 px

- **Evidence at 375 px:** the 252 px sidebar stays, the header loses its logo and search, and every
  screen scrolls sideways (up to 1,053 px on the Dashboard).
- **Effect:** the Desk cannot be used on a phone, and is awkward on a tablet.
- **Fix:** depends on a decision (roadmap, D3). If tablets are in scope: a collapsing sidebar and
  tables that scroll inside their cards.

### 10. Each screen rebuilds the same parts

- **Evidence:** three drawers and a menu with their own Escape handling (`CustomerDrawer`,
  `OfferDrawer`, `StaffDrawer`, `RowMenu`), beside native `<dialog>` in Lines, Plans and Stock; tabs,
  search boxes and pagination written per screen with different looks ("Page 1 of 3" in Customers,
  numbered pages in Lines).
- **Effect:** the same action behaves a little differently on each screen, and every fix has to be
  made several times.
- **Fix:** a small shared set: Button, Field, SearchBox, Tabs, DataTable, Pagination, Drawer,
  ConfirmDialog, EmptyState, ErrorNote.

## Low

### 11. Dashboard composition

- The top-ups chart is about 100 px tall inside a 450 px card; the rest is empty.
- In "Lines by state" the label and the number touch ("Suspended9").
- The greeting takes the most prominent place; the lines needing attention are at the bottom.

### 12. Wallet shows kobo before naira

- **Evidence:** the ledger column is "Amount (kobo)": `+293,400 (₦2,934.00)`.
- **Fix:** naira first; keep kobo for auditors as the secondary value or a tooltip.

### 13. Colours and spacing are written by hand

- **Evidence:** 68 distinct colour values in `src` against 13 theme variables; 80 inline styles;
  chart colours passed as literals.
- **Fix:** add the missing variables (soft tints, danger text, chart colours) and replace literals as
  screens move onto shared components.

### 14. Leftovers

- `src/App.css`: the Vite template's stylesheet; nothing imports it.
- `src/screens/lines/SuspendDialog.tsx`: marked "delete once the project lead agrees".
- `web/desk/README.md`: describes a mock sign-in and a zip install that no longer apply.
- Deleting files needs the project lead's approval.

### 15. Small accessibility gaps

- The "line does not exist" page has no `<h1>`.
- The logo `<img>` has no width or height, so the header shifts while it loads.
- Search inputs sit outside a `<form>`; they filter as you type, so this matters little.

## Not problems

Checked and found sound: no console errors on any screen; loading and error states with "Try again"
on the screens visited; reasons required for sensitive actions; the tab, search and page of list
screens kept in the address bar; permission guards on both the menu and the address.
