# Data flow diagrams

What data moves, where it is kept and where it crosses a trust boundary.

| Shape | Means |
| ----- | ----- |
| Rectangle | An outside party |
| Circle | A process |
| Cylinder | A data store |
| Dashed box | A trust boundary |

## Level 0: the system as one process

```mermaid
flowchart LR
    customer["Customer"]
    staff["Staff"]
    phone["Phone and SIM"]
    paystack["Paystack"]
    bia["BIA (NIMC data)"]
    carrier["Carrier for calls<br/>to other networks"]
    ncc["NCC"]
    P(("Ratelplus<br/>Subscriber<br/>Platform"))

    customer -->|"voucher PIN, payment amount, 555 menus"| P
    P -->|"balance, texts"| customer
    staff -->|"customer, sale, KYC decision"| P
    P -->|"lines, money, reports"| staff
    phone <-->|"LTE, internet, calls, texts"| P
    P -->|"amount, reference"| paystack
    paystack -->|"payment result"| P
    P -->|"NIN"| bia
    bia -->|"NIMC identity"| P
    P <-->|"call signalling and audio"| carrier
    staff -.->|"monthly KYC file, sent by hand"| ncc
```

## Level 1: the main processes

```mermaid
flowchart TB
    staff["Staff"]
    customer["Customer"]
    phone["Phone"]
    bia["BIA"]
    paystack["Paystack"]

    P1(("1<br/>Customers<br/>and KYC"))
    P2(("2<br/>Lines"))
    P3(("3<br/>Provisioning<br/>RatelLink"))
    P4(("4<br/>LTE core<br/>and IMS"))
    P5(("5<br/>Metering"))
    P6(("6<br/>Rating and<br/>charging"))
    P7(("7<br/>Top-ups and<br/>purchases"))
    P8(("8<br/>Data gate"))
    P9(("9<br/>Network<br/>reports"))

    D1[("D1 customer, KYC")]
    D2[("D2 line, SIM,<br/>number, plan")]
    D3[("D3 wallet, ledger,<br/>buckets, vouchers, payments")]
    D4[("D4 usage_record,<br/>call_record")]
    D5[("D5 ratel_link<br/>encrypted keys")]
    D6[("D6 open5gs<br/>subscribers")]
    D7[("D7 network reports")]

    staff -->|"identity, NIN"| P1
    P1 <-->|"NIN, identity"| bia
    P1 --> D1
    D1 -->|"KYC status"| P2
    staff -->|"sell, activate, suspend"| P2
    P2 <--> D2
    P2 -->|"IMSI, number, speeds"| P3
    P3 <--> D5
    P3 -->|"keys, address, speeds"| D6
    D6 --> P4
    phone <--> P4
    P4 -->|"byte counters, call rows"| P5
    P3 -->|"address to IMSI"| P5
    P5 --> D4
    D4 --> P6
    P6 <--> D3
    P6 -->|"out of data, expired, restored"| P2
    P4 <-->|"may this call or text go?"| P6
    customer -->|"PIN, amount"| P7
    P7 <-->|"amount, result"| paystack
    P7 --> D3
    P7 -->|"data bought"| P2
    D2 -->|"lines whose data stops"| P8
    P8 -->|"blocked addresses"| P4
    P4 -->|"services, counts"| P9
    P9 --> D7
    D7 --> staff
```

## Level 2: money

Processes 6 and 7 in detail. Every change of a balance goes through the ledger.

```mermaid
flowchart LR
    customer["Customer"]
    staff["Staff"]
    paystack["Paystack"]
    voice["Voice VM"]

    M1(("7.1<br/>Redeem<br/>voucher"))
    M2(("7.2<br/>Take<br/>payment"))
    M3(("7.3<br/>Sell plan<br/>or bundle"))
    M4(("6.1<br/>Rate<br/>usage"))
    M5(("6.2<br/>Authorise<br/>call or text"))
    M6(("6.3<br/>Charge<br/>calls"))
    M7(("6.4<br/>Check<br/>daily"))

    V[("voucher, attempts")]
    Y[("payment")]
    L[("ledger_entry<br/>append only")]
    W[("wallet")]
    B[("allowance_bucket")]
    R[("call_reservation")]
    U[("usage_record")]
    C[("call_record")]

    customer -->|PIN| M1
    M1 <--> V
    M1 -->|"+ top_up"| L
    customer -->|amount| M2
    M2 <-->|"start, verify"| paystack
    M2 <--> Y
    M2 -->|"+ top_up"| L
    staff -->|offer| M3
    customer -->|offer| M3
    M3 -->|"- purchase, - vat"| L
    M3 -->|"new bucket"| B
    U --> M4
    M4 <-->|"bytes used"| B
    voice -->|"call, text"| M5
    W -->|balance| M5
    M5 <-->|"hold"| R
    M5 -->|"- sms"| L
    C --> M6
    M6 -->|"- call"| L
    M6 -->|"settle"| R
    L -->|"same transaction"| W
    L --> M7
    W --> M7
```

## Level 2: metering

Processes 4, 5 and 8 in detail.

```mermaid
flowchart LR
    phone["Phone"]
    subgraph up["core-up"]
        O(("UPF<br/>ogstun"))
        N[("nftables counters")]
        A1(("5.1<br/>Read<br/>usage"))
        S1[("spool, last reading")]
        G(("8<br/>Data<br/>gate"))
        K[("blocked set")]
    end
    subgraph vo["voice"]
        S(("S-CSCF"))
        Q[("MySQL<br/>call rows")]
        A2(("5.2<br/>Join<br/>calls"))
        S2[("spool, position")]
    end
    subgraph cp["core-cp"]
        RL(("RatelLink"))
    end
    subgraph bss["bss-app"]
        API(("5.3<br/>Keep<br/>records"))
        D[("usage_record,<br/>call_record,<br/>live_call")]
        BL(("List lines<br/>to stop"))
        LN[("line")]
    end

    phone <--> O
    O --> N --> A1
    A1 <--> S1
    RL -->|"address to IMSI"| A1
    A1 -->|"IMSI, interval, bytes"| API
    phone --> S --> Q --> A2
    A2 <--> S2
    A2 -->|"numbers, times, reason"| API
    API --> D
    LN --> BL -->|IMSIs| G
    RL -->|"address to IMSI"| G
    G --> K --> O
```

## Trust boundaries

```mermaid
flowchart LR
    subgraph internet["Internet"]
        C["Customer's browser"]
        SB["Staff browser"]
        PS["Paystack"]
        BI["BIA"]
        CA["Carrier"]
    end
    subgraph subs["Phones on LTE"]
        PH["Phone"]
    end
    subgraph bss["bss-app"]
        NG["nginx, TLS"]
        AP["app, local host only"]
        DB[("PostgreSQL, Redis")]
    end
    subgraph cp["core-cp"]
        NX["nginx, TLS"]
        RL["RatelLink, local host only"]
        MG[("MongoDB, local host only")]
        CC["MME, HSS, SMF, PCRF"]
    end
    subgraph up["core-up"]
        UP["SGW-U, UPF"]
        GA["meter and gate agents"]
    end
    subgraph vo["voice"]
        IMS["IMS, 555, SMS centre"]
        TR["trunk gateway"]
    end

    C -->|"B1: rate limit"| NG
    SB -->|"B2: sign-in, role"| NG
    PS -->|"B3: address list, signature"| NG
    AP -->|"B4: HTTPS, our key"| PS
    AP -->|"B4"| BI
    NG --> AP --> DB
    AP -->|"B5: address list, API key"| NX
    GA -->|"B5"| NX
    NX --> RL --> MG
    CC --> MG
    GA -->|"B6: address list, API key"| NG
    IMS -->|"B6"| NG
    PH -->|"B7: SIM authentication"| CC
    PH --> UP
    PH --> IMS
    TR <-->|"B8: known carrier only"| CA

    classDef box stroke-dasharray: 5 5
    class internet,subs,bss,cp,up,vo box
```

| Boundary | Protected by |
| -------- | ------------ |
| B1 Public page and redemption | Rate limit at the proxy, 5 wrong PINs an hour per number, one answer for every refusal. The proxy adds the API key, so the browser never has one |
| B2 Staff | Password, lockout, session cookie, role permission on every operation. Public on the lab until the VPN (decision 61, risk R-20) |
| B3 Webhook | Paystack's addresses only, signature on the raw bytes, then the payment is asked for again |
| B4 Leaving Ratelplus | HTTPS. The key is in an owner-only environment file. Answers are never logged |
| B5 Into RatelLink | TLS, address list, a key per calling system stored as a hash ([ADR 0007](../adr/0007-api-key-verification-and-rotation.md)) |
| B6 Into RatelBSS from the VMs | TLS, address list per path, a key per system |
| B7 Phones | Mutual authentication with the SIM's keys |
| B8 Other networks | One trunk gateway ([ADR 0018](../adr/0018-off-net-calls-through-a-trunk-gateway-on-the-voice-vm.md)) |

## Personal data

| Data | Kept in | Who sees it | Leaves to |
| ---- | ------- | ----------- | --------- |
| Name, date of birth, contact, address | `customer` | agent, admin, auditor | NCC, in the monthly file, for verified customers |
| NIN | `customer.id_number` | agent, admin, auditor as the customer page shows it | **BIA**, at each check; NCC |
| NIMC's record with a **photo** | `customer_nimc_record`, in PostgreSQL | No screen shows it. An admin gets most of its text fields in the NCC file | NCC, without the photo |
| NIN check outcomes and KYC decisions | `customer_audit` | agent, admin, auditor | nobody |
| Phone number, IMSI, ICCID | `line`, `sim`, `number`; RatelLink | roles that read lines | core network; the number also to the carrier on a call to another network |
| Who called whom, when, how long | `call_record`, MySQL on voice | agent, admin, auditor, on the line page; admin and NOC, every call of the last 7 days | nobody |
| Who is on a call with whom now | `live_call`, only the last list | admin and NOC | nobody |
| Data used per interval | `usage_record` | roles that read lines | nobody |
| Texts we send | `customer_sms` | nobody on screen | the customer |
| Texts between phones | SMS centre on voice, until delivered, up to 72 hours | nobody | the receiver |
| Payment | `payment`: amount, reference, status | agent, admin, auditor | **Paystack** gets the amount, our reference and one fixed Ratelplus email, not the customer's. Card details are never ours |
| SIM keys (Ki, OPc) | RatelLink encrypted; Open5GS in plain text | nobody, no operation returns them | never |

Still open, for compliance (`TODO`): how long each of these is kept, what happens to the NIMC record and photo
after a customer leaves, and the agreement that covers sending NINs to BIA. Rules:
[SECURITY_AND_PRIVACY.md](../SECURITY_AND_PRIVACY.md).

Logs hold none of it: values are passed as fields and sensitive ones are redacted by name
(`services/common/logging.py`).
