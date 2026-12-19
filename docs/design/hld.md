# High level design

What the platform is, its parts, where they run and why it is built this way. As built, from the code on `main`
in December 2026. Principles and boundaries are in [ARCHITECTURE.md](../ARCHITECTURE.md); this page draws them.

## Purpose and scope

Ratelplus runs its own LTE network. This platform sells lines on it, switches them on, meters and charges what
they use, takes payment and shows staff and customers what they need.

| In scope | Not in scope |
| -------- | ------------ |
| Customers and KYC, SIM and number stock, plans and bundles, lines, wallets, vouchers, payments, rating, prepaid calls and texts, self-care by 555, the network status page | Radio planning, devices, roaming, number portability, 5G, accounting |

## System context

```mermaid
flowchart TB
    C["Customer<br/>phone, browser"]
    S["Staff<br/>agent, admin, NOC, auditor"]
    R["<b>Ratelplus Subscriber Platform</b><br/>sells, provisions, meters, charges"]
    N["LTE core and IMS<br/>Open5GS, Kamailio"]
    P["Paystack<br/>card payments"]
    B["BIA<br/>NIN check"]
    T["Carrier<br/>other networks"]

    C -->|"recharge, buy, balance"| R
    S -->|"RatelDesk"| R
    R -->|"who may use the network"| N
    N -->|"what each line used"| R
    R <-->|"payments"| P
    R -->|"NIN"| B
    C <-->|"LTE, VoLTE"| N
    N <-->|"calls"| T
```

## Parts

One repository, three deployables, one small collector. No message bus, no Kubernetes.

```mermaid
flowchart TB
    subgraph clients["Clients"]
        DESK["RatelDesk<br/>React, TypeScript"]
        PAY["RatelPay<br/>one HTML page"]
    end
    subgraph app["app (bss-app)"]
        LINES["bss_lines<br/>customers, stock, lines"]
        MONEY["bss_money<br/>ledger, rating, payments"]
        METER["meter_api<br/>usage, calls"]
        WATCH["network_watch"]
    end
    subgraph link["ratel-link (core-cp)"]
        RL["RatelLink<br/>provisioning"]
    end
    subgraph agents["meter-agent"]
        DA["data mode<br/>core-up"]
        GA["gate mode<br/>core-up"]
        CA["call mode<br/>voice"]
    end
    NW["netwatch<br/>on three VMs"]
    SC["555 service, SMS centre<br/>voice"]
    PG[("PostgreSQL")]
    RD[("Redis")]
    MG[("MongoDB")]

    DESK --> LINES
    DESK --> MONEY
    DESK --> WATCH
    PAY --> MONEY
    SC --> MONEY
    MONEY --> LINES
    MONEY --> METER
    LINES -->|"Contract 1"| RL
    RL --> MG
    DA -->|"Contract 2"| METER
    CA -->|"Contract 2"| METER
    GA --> LINES
    DA -->|assignments| RL
    GA -->|assignments| RL
    NW --> WATCH
    app --> PG
    app --> RD
```

| Part | Responsibility | Detail |
| ---- | -------------- | ------ |
| `app` | All business rules and data. One process, split in modules | [lld.md](lld.md#modules) |
| `ratel-link` | The only writer to the core's subscribers. Holds the SIM keys | [lld.md](lld.md#ratellink) |
| `meter-agent` | Reads counters and call records, keeps the data gate | [lld.md](lld.md#meter-agent) |
| `netwatch` | Reports each network VM's health. Reads only | [sequences.md](sequences.md#16-the-network-page) |
| RatelDesk, RatelPay | Screens. No business rules | [desk design system](../desk-design-system.md) |
| Network configuration | Open5GS, Kamailio, the 555 service and the SMS centre (`network/`) | Network team |

## The two touch points

Business software meets the network in two places only. Tests in `tests/architecture/` keep it so.

1. **RatelLink** tells the network a line exists, its number and its speeds.
2. **RatelMeter** tells the business what a line used.

Two checks run beside them, both pulled from or asked of RatelBSS by the network side: the data gate (which lines'
internet stops, [ADR 0016](../adr/0016-data-is-stopped-on-core-up-not-in-the-hss.md)) and prepaid control (may
this call start, [ADR 0013](../adr/0013-prepaid-calls-and-sms-authorised-by-bss-app.md)). RatelBSS never calls into
the voice VM or core-up.

## Deployment

```mermaid
flowchart TB
    NET["Internet"]
    ENB["eNodeBs"]
    subgraph bss["bss-app"]
        NG1["nginx, TLS"]
        APP["ratel-app"]
        JOBS["timers: rating, calls,<br/>ledger check, backup"]
        PG[("PostgreSQL 16, Redis 7")]
    end
    subgraph cp["core-cp"]
        NG2["nginx, TLS"]
        RL["ratel-link"]
        MG[("MongoDB 7")]
        MME["MME, HSS, SMF, PCRF"]
    end
    subgraph up["core-up"]
        UPF["SGW-U, UPF"]
        MA["ratel-meter, ratel-gate<br/>nftables"]
    end
    subgraph vo["voice"]
        IMS["P/I/S-CSCF, rtpengine,<br/>DNS, MySQL"]
        SC["555 service, SMS centre"]
        CM["ratel-meter-calls,<br/>customer SMS timer"]
        TG["trunk gateway"]
    end

    NET --> NG1 --> APP --> PG
    JOBS --> PG
    APP -->|HTTPS| NG2 --> RL --> MG
    JOBS -->|HTTPS| NG2
    MME --> MG
    ENB -->|S1-MME| MME
    ENB -->|S1-U| UPF --> NET
    MME <-->|"PFCP, GTP"| UPF
    MME <-->|"Diameter Rx, Cx"| IMS
    UPF <-->|"ims traffic"| IMS
    MA -->|HTTPS| NG1
    MA -->|HTTPS| NG2
    SC -->|HTTPS| NG1
    CM -->|HTTPS| NG1
    TG <--> NET
```

`ratel-netwatch` also runs on core-cp, core-up and voice. Monitoring (RatelOps: Prometheus, Grafana) is planned on
its own VM. Host addresses are not in this repository. How to deploy: [runbooks/deploying.md](../runbooks/deploying.md).

Trust boundaries and what protects each: [data-flow.md](data-flow.md#trust-boundaries).

## Technology

| Area | Choice | Why |
| ---- | ------ | --- |
| Services | Python 3.12, FastAPI, Pydantic 2 | One language for the team, the contract is checked against the code |
| Business data | PostgreSQL 16, SQLAlchemy 2, Alembic | Transactions and row locks for money and line states |
| Idempotency answers | Redis 7 | Short-lived, kept 24 hours |
| Subscribers and keys | MongoDB 7 | Open5GS needs it. RatelLink uses the same server with its own database |
| Core and voice | Open5GS 2.8, Kamailio IMS, rtpengine | Open source, nobody outside can switch it off |
| RatelDesk | React 19, TypeScript, Vite ([ADR 0010](../adr/0010-frontend-stack.md)) | |
| RatelPay | Plain HTML and JavaScript | Opens in under 3 seconds on 3G |
| Running | systemd services and timers, nginx | The simplest thing that works |

## Quality goals

| Goal | How |
| ---- | --- |
| Money is never lost or made twice | Append-only ledger, unique references, whole kobo, daily check ([ADR 0009](../adr/0009-ledger-append-only-in-the-database.md)) |
| A repeated request is harmless | [Idempotency table](lld.md#idempotency) |
| One change to a line at a time | Row lock ([ADR 0012](../adr/0012-changes-to-one-line-take-turns.md)) |
| SIM keys stay secret | Encrypted in RatelLink, never in RatelBSS, logs or answers ([ADR 0006](../adr/0006-ki-opc-encryption-at-rest.md)) |
| Who did what is known | Audit rows for every line, customer, catalogue, voucher and RatelLink change |
| A bad release does not stop the network | RatelBSS has its own VM; attach and calls do not need it, apart from the prepaid limit |
| The contract is true | `contracts/openapi.yaml` is tested against the running code |

## When something fails

| Fails | Customers notice | What the platform does |
| ----- | ---------------- | ---------------------- |
| bss-app | No sales, top-ups or 555 answers. Phones keep working | Calls allowed for 2 minutes each, texts sent unchecked, the data gate keeps its last list, agents spool and replay |
| RatelLink | No activation, suspension or speed change | RatelBSS answers 502 and changes nothing. The rating job tries again every 5 minutes |
| core-cp | New attaches fail, data sessions stop being set up | Needs the network team |
| core-up | No internet, no VoLTE | Needs the network team |
| voice | No calls or texts, internet works | Queued texts go out when it is back |
| Redis | Nobody can activate, suspend, reinstate or terminate | `/readyz` says not ready. Money does not use it |
| Paystack | No new card payments | Pending ones are asked for again for 24 hours. Vouchers work |
| BIA | No automatic KYC | An admin decides with the documents |

Each VM is a single point of failure: there is no second bss-app, core-cp, core-up or voice. Open risks:
[RISK_REGISTER.md](../RISK_REGISTER.md).

## Decisions

| Decision | Record |
| -------- | ------ |
| One repository, layers inside each component | [0001](../adr/0001-repository-layout.md), [0008](../adr/0008-code-organisation-inside-components.md) |
| SIM keys encrypted, API keys hashed and rotated | [0006](../adr/0006-ki-opc-encryption-at-rest.md), [0007](../adr/0007-api-key-verification-and-rotation.md) |
| Ledger append-only in the database (proposed, built) | [0009](../adr/0009-ledger-append-only-in-the-database.md) |
| Changes to one line take turns (proposed, built) | [0012](../adr/0012-changes-to-one-line-take-turns.md) |
| Prepaid calls and texts (proposed, built) | [0013](../adr/0013-prepaid-calls-and-sms-authorised-by-bss-app.md) |
| Roles and a read-only Network page | [0014](../adr/0014-rateldesk-roles-and-a-read-only-network-page.md) |
| Recharge cards with one 16-digit PIN | [0015](../adr/0015-recharge-cards-have-one-16-digit-pin.md) |
| Data stops on core-up, not in the HSS | [0016](../adr/0016-data-is-stopped-on-core-up-not-in-the-hss.md) |
| Calls to other networks through a trunk gateway | [0018](../adr/0018-off-net-calls-through-a-trunk-gateway-on-the-voice-vm.md) |
| Router lines get an attach-only session first | [0019](../adr/0019-router-lines-get-an-attach-only-session-first.md) |

Not decided yet: [DECISIONS_PENDING.md](../DECISIONS_PENDING.md).
