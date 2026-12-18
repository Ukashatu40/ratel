# System design

How the RatelPlus Subscriber Platform is built, in diagrams. It describes the code as it is, not the plan.

| Read | To know |
| ---- | ------- |
| 1. [High level design](hld.md) | What the system is, its parts, where they run, what happens when one fails |
| 2. [Use cases](use-cases.md) | Who uses it and for what, roles and permissions |
| 3. [Data flow](data-flow.md) | What data moves where, trust boundaries, personal data |
| 4. [Sequences](sequences.md) | The 16 main flows step by step |
| 5. [Low level design](lld.md) | Layers, classes, states, jobs, rules, locking, idempotency |
| 6. [ERD](erd.md) | Every table and its relations, RatelLink's collections |
| [ratelbss.dbml](ratelbss.dbml) | RatelBSS and RatelMeter's database as code for [dbdiagram.io](https://dbdiagram.io/d) |
| [ratellink.dbml](ratellink.dbml) | RatelLink's database, the same way |

## How to see the diagrams

- **On GitHub**: open the page. GitHub draws Mermaid diagrams, and you can zoom them.
- **In VS Code**: install a Mermaid preview extension, then open the Markdown preview.
- **One diagram as an image**: copy its `mermaid` block into [mermaid.live](https://mermaid.live).
- **The databases**: paste [ratelbss.dbml](ratelbss.dbml) or [ratellink.dbml](ratellink.dbml) into [dbdiagram.io](https://dbdiagram.io/d). It exports PNG,
  PDF and SQL.

mermaid.live and dbdiagram.io are outside services. These files hold structure only, so they are safe to paste.
Never paste data there.

## Notation

| Diagram | Reads as |
| ------- | -------- |
| ERD | Two bars: one. Circle and bar: none or one. Circle and crow's foot: none or many. PK, FK, UK are primary, foreign and unique keys |
| Class | Dashed line with a hollow arrow: implements. Solid arrow: uses. `interface`: a port other code can replace |
| Sequence | Solid arrow: a request. Dashed: the answer. `alt`: one of these happens |
| Data flow | Rectangle: outside party. Circle: process. Cylinder: store |

"Planned" and `TODO` mark what is not built or not decided.

## Keeping it true

| Changed | Do |
| ------- | -- |
| A table | `python scripts/docs/generate_dbml.py`, then [erd.md](erd.md) |
| A RatelLink collection | [ratellink.dbml](ratellink.dbml), by hand, and [erd.md](erd.md) |
| An API operation | The operations table in [lld.md](lld.md#api-operations-by-module) |
| A line state or move | The state diagram in [lld.md](lld.md#line-states) |
| A role or permission | The table in [use-cases.md](use-cases.md#roles-and-permissions) |
| A main flow | [sequences.md](sequences.md) |

`tests/tooling/test_design_docs.py` fails when any but the last is forgotten. Nothing checks the last one but the
reviewer.

Rules live elsewhere and win over these pages: [PRODUCT_RULES.md](../PRODUCT_RULES.md),
[the contract](../../contracts/openapi.yaml), [ADRs](../adr/), [ENGINEERING_RULES.md](../ENGINEERING_RULES.md).
