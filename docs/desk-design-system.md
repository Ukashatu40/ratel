# RatelDesk design system

- **Date:** 2026-12-08
- **Status:** Direction "Signal" approved by the project lead on 2026-12-08, with reservations
  ("kinda yes"), so details may still change as screens are moved over. The state colours are
  approved. The shared foundation and the shared list, form and record parts are implemented, and
  most screens are moved onto them (see "What is implemented").
- **Based on:** [desk-frontend-audit.md](desk-frontend-audit.md),
  [desk-feature-inventory.md](desk-feature-inventory.md)
- **Companion:** [desk-ux-specification.md](desk-ux-specification.md) (shell, navigation, screens,
  interaction)

## What the brand gives us

Taken only from what is in the repository:

| Source | What it shows |
| ------ | ------------- |
| `web/desk/public/ratel_logo.png` | "Ratel" in navy italics; a quarter signal dial drawn as arcs in yellow, red and green; "Power to connect" in green |
| `web/desk/src/styles/theme.css` | Navy `#00338d`, green `#008751`, red `#e4002b`, yellow `#ffcc00`; Inter as the typeface |

No other brand material was available. This system uses those four colours and Inter, and adds no
new brand colour. One correction: today's header stripe is red, yellow and **blue**; the logo's arcs
are red, yellow and **green**, so the stripe follows the logo.

## Three directions considered

All three use the same brand colours, type and tokens. They differ in where the brand sits, how a
person moves around, and how state is shown. A preview of the Lines screen in each was built with
synthetic data and checked at 1280 px and 390 px (it is a working file, not part of the repository).

### 1. Ledger

Everything light: white top bar, light sidebar, hairline rules, state as a tinted label.

- **For:** closest to today, so the least work and the least retraining.
- **Against:** the brand is reduced to the logo and a 3 px stripe. It reads as a tidy version of the
  current Desk, not a considered product.

### 2. Signal (recommended)

A navy rail carries the brand and the navigation; the work surface is white and dense. A line's
state is drawn as the signal arc from the Ratel logo: three arcs for full service, fewer as service
is reduced.

- **For:** the identity comes from the company's own mark, not from decoration. State reads by shape
  as well as colour, which helps colour-blind staff and survives a poor monitor. The rail collapses
  to icons, giving tables the width the audit found missing at 1280 px.
- **Against:** the arc glyph is new and must be learned; every state keeps its word beside it for
  that reason.

### 3. Switchboard

No sidebar. A large search box in a navy top bar is the main way to move; the menu is one row of
links; tables run edge to edge.

- **For:** the fastest layout for experienced staff, and the most room for tables.
- **Against:** an admin has ten menu entries, which is tight in one row at 1280 px and cannot be
  grouped. New staff lose the map of what the Desk can do. Search-first only works once search
  covers customers and SIMs as well as lines.

### Recommendation

**Signal**, with one thing taken from Switchboard: pressing `/` puts the cursor in the search box.
It is the only direction whose character comes from Ratel itself, and it fixes the width problem
without hiding the menu.

## Principles

1. **Tables before cards.** A list of records is a table. Cards are for a single record's summary
   and for the few figures on the Dashboard.
2. **One bold thing.** The signal arc. Everything else is quiet: no gradients, no decorative
   shadows, no motion that the person did not cause.
3. **Dense, not cramped.** 40 px rows, 13 to 14 px text, about 15 rows on a 1366 x 768 laptop.
4. **Never colour alone.** State always has a word, and for lines a shape.
5. **Say what is known.** A figure the API does not have is shown as "Not known", never a zero.

## Tokens

### Colour

| Token | Value | Use |
| ----- | ----- | --- |
| `--navy-900` | `#001f5c` | Pressed state on navy |
| `--navy-800` | `#002a75` | The rail |
| `--navy-700` | `#00338d` | Brand navy: primary buttons, links, selected tab, focus ring |
| `--navy-100` | `#dbe6fa` | Selected row |
| `--navy-50` | `#eef3fc` | Row hover, selected menu item on light |
| `--green` | `#008751` | Brand green: stripe, charts |
| `--red` | `#e4002b` | Brand red: stripe, charts |
| `--yellow` | `#ffcc00` | Brand yellow: stripe, avatar, focus ring on navy. Never as text on white |
| `--ink` | `#0f2038` | Text |
| `--ink-2` | `#3a4a63` | Secondary text, menu items |
| `--muted` | `#55647a` | Labels, hints, placeholders |
| `--line` | `#e3e9f2` | Row rules, card borders |
| `--line-strong` | `#c9d3e1` | Input borders, table header rule |
| `--surface` | `#ffffff` | Tables, cards, inputs |
| `--canvas` | `#f5f7fb` | Page background |
| `--sunken` | `#eef2f8` | Hover on white, disabled fill |

Status pairs (text on its tint):

| Meaning | Text | Tint | Contrast |
| ------- | ---- | ---- | -------- |
| Good | `#00663d` | `#e3f4ea` | 6.2 : 1 |
| Attention | `#7a5c00` | `#fff4c7` | 5.7 : 1 |
| Problem | `#b3001f` | `#fde6ea` | 6.0 : 1 |
| Information | `#00338d` | `#e8effc` | 9.8 : 1 |
| Inactive | `#3a4a63` | `#eef2f8` | 8.0 : 1 |

Contrast was calculated for every pair above; all pass WCAG AA for small text. Today's muted text
(`#64748b` on `#f3f6fb`) is 4.4 : 1 and fails, which is why `--muted` is darker here.

**State colours changed (approved 2026-12-08).** Out of data and expired were red, and suspended
was amber. Now: red only where a line is blocked (suspended); amber where service is reduced (out of
data, expired); blue for awaiting activation; grey for terminated. Staff had learned the old
colours, so tell them when this ships. The dashboard's "Lines by state" chart uses the same colours.

### Line state: the signal arc

| State | Arcs | Colour | Word shown |
| ----- | ---- | ------ | ---------- |
| Active | 3 | Good | Active |
| Out of data | 2 | Attention | Out of data |
| Expired | 1 | Attention | Expired |
| Suspended | 0 (outline only) | Problem | Suspended |
| Awaiting activation | Dotted | Information | Awaiting activation |
| Terminated | None, a dash | Inactive | Terminated |

The arc is used only for a line's state. KYC status, voucher batches, staff accounts and network
services use a plain tinted label, so the arc keeps its meaning.

### Type

One family: Inter (already bundled as `@fontsource-variable/inter`). No second typeface.

| Role | Size / line | Weight |
| ---- | ----------- | ------ |
| Page title | 20 / 28 | 600 |
| Section title | 16 / 24 | 600 |
| Body, table cells, inputs | 14 / 20 | 400 |
| Table header, labels, hints | 12 / 16 | 600 for headers, 400 for hints |
| Key figure (Dashboard, wallet) | 28 / 32 | 600 |

- Numbers, money, phone numbers, ICCIDs and IMSIs use Inter's tabular figures with a slashed zero
  (`font-variant-numeric: tabular-nums slashed-zero`) and never wrap. No monospace face.
- Long identifiers are grouped in fours for reading and copied without spaces.
- Sentence case everywhere. No all-capitals labels.
- Text lines are at most about 78 characters.

### Spacing, shape and depth

| Token | Values |
| ----- | ------ |
| Spacing | 4, 8, 12, 16, 24, 32 px |
| Radius | 4 px labels; 6 px buttons, inputs, menu items; 8 px tables and cards; 12 px dialogs and drawers |
| Border | 1 px `--line`; inputs 1 px `--line-strong` |
| Shadow | None on cards and tables. One shadow, for things that float: menus, drawers, dialogs, toasts (`0 8px 24px rgba(15,32,56,.14)`) |
| Control height | 32 px; 40 px for the primary action of a form and on touch screens |
| Table row | 40 px; header 32 px |

Today every card has a 16 px radius and a soft shadow. Removing both from tables and cards is the
largest visible change, and the one that most makes the Desk read as a tool.

### Breakpoints

| Name | Width | What changes |
| ---- | ----- | ------------ |
| Wide | 1440 px and up | Rail open; Dashboard figures in four columns |
| Laptop | 1024 to 1439 px | Rail open, or collapsed to icons by choice; figures in two columns |
| Tablet | 768 to 1023 px | Rail collapsed to icons; tables scroll inside their frame |
| Phone | below 768 px | Rail becomes a menu behind a button; tables show their first columns and scroll |

### Icons

The existing set in `src/components/ui.tsx` (24 px grid, 1.75 px stroke, no fill), drawn at 18 px in
the rail and 16 px in buttons. Icons never appear without a label, except in the collapsed rail,
where each has a tooltip and an accessible name.

## Components

Each exists once and is used by every screen. Names are proposals.

| Component | Variants and rules |
| --------- | ------------------ |
| `Button` | Primary (navy), secondary (white with border), quiet (text only), danger (red, only inside a confirmation). One primary per view. A busy button keeps its width and shows "Saving..." |
| `Field` | Label above, hint below, error below in Problem colour with an icon. Required fields are not starred; optional ones say "(optional)" |
| `SearchBox` | Filters as you type after 2 characters; a clear button; `/` focuses the global one |
| `Picker` | Type-to-search list for long lists (numbers, SIMs, customers). Shows "Showing 20 of 4,812. Keep typing." when cut |
| `Tabs` | With counts. The open tab lives in the address bar |
| `DataTable` | Sticky header, 40 px rows, right-aligned numbers, a single "..." row menu named for its row, an empty row and skeleton rows. Scrolls inside its frame, never the page |
| `Pagination` | "1 to 25 of 137", Previous, Next, and a rows-per-page choice |
| `StateLabel` | Tinted label with a word; `LineState` adds the arc |
| `Drawer` | From the right, 480 px, for looking at or editing one record without leaving the list. Native `<dialog>`: focus stays inside, Escape closes, focus returns to the row |
| `ConfirmDialog` | Centred, 440 px. Says what will happen and to which record, asks for a reason where the API requires one, and names its button after the action ("Suspend line") |
| `Toast` | Bottom right, one line, `role="status"`, gone after 5 seconds; errors stay until dismissed |
| `EmptyState` | One sentence on why it is empty and one action |
| `ErrorNote` | What failed, in plain words, with "Try again" |
| `Skeleton` | Grey bars in the shape of the content; no spinners for page content |
| `KeyFigure` | Label, figure, one line of context. No icon tile, no sparkline unless the API has the history |

## States every control has

| State | Rule |
| ----- | ---- |
| Hover | Background one step darker (`--sunken`, or `--navy-800` on primary) |
| Focus | 2 px ring, 2 px offset: navy on light surfaces, yellow on navy. Never removed |
| Active | One step darker again; no movement |
| Disabled | 50 % opacity, `not-allowed` cursor, and a reason nearby when it is not obvious |
| Loading | The control is busy and disabled only while its request runs |
| Selected | Navy text and a navy marker (tab underline, menu fill) |

## Motion

- Only in answer to an action: a drawer slides in over 160 ms, a dialog fades in over 120 ms, a row
  highlights for a second after it changes.
- Nothing moves on page load. No hover lifts.
- With `prefers-reduced-motion`, all of it is instant.

## Not part of this system

- A dark theme.
- New brand colours, illustrations or marketing-style sections.
- Any change to what the screens do. Behaviour is in
  [desk-ux-specification.md](desk-ux-specification.md).

## What is implemented

The shared foundation and the parts every screen is built from, on 2026-12-08.

| Part | Where |
| ---- | ----- |
| Tokens, type, focus ring, buttons, fields, labels, tables, tabs, alerts, skeleton, empty state, menu, dialog, drawer, toast, tooltip, motion | `web/desk/src/styles/theme.css` |
| Page layout (`.page`), key figures (`.figures`), name and value pairs (`.facts`), choices (`.choice-list`), search results (`.finds`), `.timeline`, `.pager` | `web/desk/src/styles/theme.css` |
| Shell: rail with grouped menu, icon-only rail, phone menu, top bar with search (`/`), account menu | `web/desk/src/components/layout/` |
| Line state (arc and word), icons, labels | `web/desk/src/components/ui.tsx` |
| `PageHeader` (breadcrumb, title, context, actions) | `web/desk/src/components/PageHeader.tsx` |
| `Tabs` (with counts, arrow keys) | `web/desk/src/components/Tabs.tsx` |
| `SearchBox` (2 characters, 250 ms, clear button) | `web/desk/src/components/SearchBox.tsx` |
| `Pagination` ("1 to 25 of 137", Previous, Next) | `web/desk/src/components/Pagination.tsx` |
| `SkeletonRows`, `ErrorNote` (says what failed, offers "Try again") | `web/desk/src/components/TableStates.tsx` |
| `KeyFigure` | `web/desk/src/components/KeyFigure.tsx` |
| `Drawer` (focus moves in, Escape closes, focus returns to the opener) | `web/desk/src/components/Drawer.tsx` |
| `Menu`, `MenuItem`, `MenuLink`, `MenuNote` | `web/desk/src/components/Menu.tsx` |
| `Dialog` (native `<dialog>`) | `web/desk/src/components/Dialog.tsx` |
| `ToastProvider`, `useToast` | `web/desk/src/components/Toast.tsx`, `toastContext.ts` |
| `Breadcrumbs`, `EmptyState` | `web/desk/src/components/` |
| `RouteError`: shown in place of a page that fails while it is drawn; no error details on screen | `web/desk/src/components/layout/RouteError.tsx` |
| `PlaceholderScreen`: a page with nothing to show and the reason (role, API, unknown address) | `web/desk/src/screens/PlaceholderScreen.tsx` |

Rules the parts carry, checked in a browser on 2026-12-08:

- A page has one `h1` (from `PageHeader`); each card's heading is an `h2`. No level is skipped.
- A page's title is the menu's label for it, and the browser tab reads "Title | RatelDesk". A tab title
  never holds a customer's name or number.
- Every table header cell has `scope`. Every chart has a text alternative that states its figures.

A screen uses these parts and does not make its own table footer, tab strip, search field, drawer or
error message. Which screens are moved over is listed in
[desk-ux-specification.md](desk-ux-specification.md) under "What is built".

The old token names (`--navy`, `--border`, `--text`, `--bg`, `--amber`, `--radius`, `--shadow`) still
work as aliases, so a screen's own CSS keeps working until that screen is moved over. Remove an
alias when nothing uses it.

Not built yet: `Picker` (a searchable SIM choice that asks the server) waits on a contract change,
because the API cannot search SIMs. Tables are the `.data-table` class inside `.table-scroll`, not a
component.
