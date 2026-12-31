# Low level design

How each component is built inside: layers, modules, classes, states, jobs and the rules that keep money
and lines right. The overview is in [hld.md](hld.md), the tables in [erd.md](erd.md), the flows step by
step in [sequences.md](sequences.md).

## Layers

Every component uses the same layers with one-way imports
([ADR 0008](../adr/0008-code-organisation-inside-components.md)). `tests/architecture/` fails the build when
an import goes the wrong way.

```mermaid
flowchart LR
    entry["main, *_cli<br/>wiring and settings"]
    api["api<br/>HTTP in and out"]
    services["services<br/>use cases, transactions"]
    domain["domain<br/>pure rules"]
    ports["repositories.ports<br/>interfaces"]
    sql["repositories.sql / mongo<br/>implementations"]
    models["models<br/>tables"]
    gateways["gateways<br/>payment provider"]

    entry --> api
    entry --> sql
    entry --> gateways
    api --> services
    services --> domain
    services --> ports
    sql -.->|implements| ports
    sql --> models
    sql --> domain
    gateways -.->|implements| domain
```

| Layer | Holds | Never holds |
| ----- | ----- | ----------- |
| `api` | Request and response shapes, permissions, the status code of each refusal | Rules |
| `services` | One use case per function, transaction boundaries, the order of steps | SQL, HTTP |
| `domain` | States, transitions, money arithmetic, checks. The clock is passed in | Database, network, logging |
| `repositories` | `ports` (interfaces) and their SQL or MongoDB implementation | Decisions |
| `models` | SQLAlchemy tables | Behaviour |
| `gateways` | The payment provider's API behind the `PaymentGateway` interface | Money rules |
| `security` | RatelLink only: key encryption and API keys | |

## Modules

| Package | Owns | Main modules |
| ------- | ---- | ------------ |
| `app.bss_lines` | Staff, customers, KYC, stock, plans, lines | `services/activation.py`, `lifecycle.py`, `line_sales.py`, `customers.py`, `nin_check.py`, `staff_auth.py`; `domain/state_machine.py`, `staff.py`, `data_gate.py`, `nin_match.py`, `ncc_kyc.py` |
| `app.bss_money` | Wallet, ledger, allowance, vouchers, payments, catalogue, prepaid control | `services/purchase.py`, `rating_job.py`, `call_charging.py`, `prepaid.py`, `payments.py`, `vouchers.py`, `voucher_batches.py`, `catalogue.py`; `gateways/paystack.py` |
| `app.meter_api` | Usage and call records | `services/ingest.py`, `query.py`, `calls.py`, `reconcile.py` |
| `app.network_watch` | The Network page | `services/network.py`; `domain/reports.py`, `registrations.py` |
| `ratel_link` | SIM keys, addresses, subscriber documents | `services/line_activation.py`, `line_deactivation.py`, `data_mode.py`, `router_mode.py`, `sim_import.py`, `ip_allocation.py`, `authentication.py` |
| `meter_agent` | Reading counters and call records, the data gate | `agent.py`, `calls/agent.py`, `gate/agent.py`, `spool/` |
| `netwatch` | The report of each network VM | `collect.py`, `main.py` |
| `common` | Error shape, JSON logs with redaction, UTC time, kobo, password hashing | |
| `web/desk` | RatelDesk | `screens/`, `components/`, `lib/` ([desk design system](../desk-design-system.md)) |
| `web/pay` | RatelPay | one file, `index.html` |

`bss_money` may import `bss_lines` and `meter_api`, never the other way. Where `bss_lines` needs an answer
from money (has this line paid for data?), it declares the interface `PaidPlanCheck` and `app/main.py` wires
the answer in.

## Classes

Interfaces are marked `interface`. Most services are functions that take repositories, so they are shown as
`service` classes with their public functions.

### Lines

```mermaid
classDiagram
    class LineState {
        <<enumeration>>
        awaiting_activation
        active
        out_of_data
        expired
        suspended
        terminated
    }
    class Transition {
        +LineState from_state
        +LineState to_state
        +tuple~RatelLinkCall~ calls
    }
    class RatelLinkCall {
        +str endpoint
        +DataMode mode
    }
    class state_machine {
        <<domain>>
        +validate_transition(from, to) Transition
    }
    class activation {
        <<service>>
        +activate_line() ActivationResult
    }
    class lifecycle {
        <<service>>
        +suspend_line() LifecycleResult
        +reinstate_line() LifecycleResult
        +terminate_line() LifecycleResult
        +mark_out_of_data() LifecycleResult
        +expire_line() LifecycleResult
        +restore_line() LifecycleResult
    }
    class LinesRepository {
        <<interface>>
        +get(line_id) Line
        +save(line)
        +retire_sim(iccid)
        +add_audit()
        +add_welcome_sms()
        +commit()
    }
    class IdempotencyStore {
        <<interface>>
        +get(endpoint, key) StoredResult
        +put(endpoint, key, result)
    }
    class PaidPlanCheck {
        <<interface>>
        +has_paid_allowance(line_id, now) bool
    }
    class RatelLinkClient {
        +activate()
        +data()
        +deactivate()
        +get_line() dict
    }
    class SqlLinesRepository
    class RedisIdempotencyStore
    class SqlPaidPlanCheck

    activation --> state_machine
    lifecycle --> state_machine
    state_machine ..> Transition
    Transition *-- RatelLinkCall
    Transition --> LineState
    activation --> LinesRepository
    activation --> IdempotencyStore
    activation --> PaidPlanCheck
    activation --> RatelLinkClient
    lifecycle --> LinesRepository
    lifecycle --> IdempotencyStore
    lifecycle --> RatelLinkClient
    LinesRepository <|.. SqlLinesRepository
    IdempotencyStore <|.. RedisIdempotencyStore
    PaidPlanCheck <|.. SqlPaidPlanCheck
```

### Ledger, purchase and rating

```mermaid
classDiagram
    class Posting {
        +int line_id
        +int amount_kobo
        +EntryKind kind
        +str reference
    }
    class LedgerRepository {
        <<interface>>
        +append(posting) StoredEntry, balance
        +find(line_id, kind, reference) StoredEntry
        +balance(line_id) int
        +mismatches() list
    }
    class ledger {
        <<service>>
        +post_entry(posting) PostingResult
    }
    class purchase {
        <<service>>
        +buy_offer() PurchaseResult
        +renew_plan_if_covered() PurchaseResult
    }
    class PurchaseRepository {
        <<interface>>
        +lock_line(line_id)
        +get_offer(kind, id)
        +buckets(line_id)
        +add_bucket(line_id, bucket)
    }
    class Bucket {
        +int data_bytes_total
        +int data_bytes_used
        +datetime valid_from
        +datetime valid_to
        +remaining_bytes int
        +is_valid_at(moment) bool
    }
    class rating {
        <<domain>>
        +rate(records, buckets, plan, as_of) RatingResult
    }
    class exhaustion {
        <<domain>>
        +action_for(state, buckets, now) ServiceAction
    }
    class rating_job {
        <<service>>
        +run_rating() RatingRun
        +restore_after_purchase() bool
        +queue_data_warnings()
    }
    class RatingRepository {
        <<interface>>
        +lines_with_unrated_usage()
        +lock_line(line_id)
        +unrated_records()
        +save_rating()
    }
    class LineControl {
        <<interface>>
        +mark_out_of_data()
        +expire()
        +restore()
    }
    class LifecycleLineControl
    class lifecycle {
        <<service, bss_lines>>
    }

    ledger --> LedgerRepository
    ledger ..> Posting
    purchase --> ledger
    purchase --> PurchaseRepository
    purchase ..> Bucket : creates
    rating_job --> rating
    rating_job --> exhaustion
    rating_job --> RatingRepository
    rating_job --> LineControl
    rating ..> Bucket
    exhaustion ..> Bucket
    LineControl <|.. LifecycleLineControl
    LifecycleLineControl --> lifecycle : state machine
```

### Top-ups: vouchers and payments

```mermaid
classDiagram
    class vouchers {
        <<service>>
        +redeem_for_number() RedeemResult
        +redeem_single_pin_for_number() RedeemResult
    }
    class VoucherRepository {
        <<interface>>
        +lock_card(card_number)
        +lock_card_by_lookup(lookup)
        +lock_msisdn(msisdn)
        +mark_used(voucher_id, line_id, now)
        +record_failed_attempt()
        +record_pin_failure()
    }
    class voucher_batches {
        <<service>>
        +request_batch()
        +advance_batch()
        +print_batch() pdf
        +lock_batch()
        +lookup_card()
        +lock_card()
    }
    class VoucherAdminRepository {
        <<interface>>
        +batch(id, lock)
        +add_cards()
        +set_batch()
        +add_event()
    }
    class payments {
        <<service>>
        +start_payment() PaymentView
        +handle_webhook() SettleStatus
        +settle_payment() SettleStatus
        +settle_pending() int
        +get_payment() PaymentView
    }
    class PaymentRepository {
        <<interface>>
        +add()
        +by_reference(reference, lock)
        +mark_succeeded()
        +mark_failed()
    }
    class PaymentGateway {
        <<interface>>
        +initialize() Checkout
        +verify(reference) Verification
        +signature_valid(body, signature) bool
        +parse_event(body) WebhookEvent
    }
    class PaystackGateway
    class LedgerRepository {
        <<interface>>
    }

    vouchers --> VoucherRepository
    vouchers --> LedgerRepository : credits once
    voucher_batches --> VoucherAdminRepository
    voucher_batches --> VoucherRepository
    payments --> PaymentRepository
    payments --> PaymentGateway
    payments --> LedgerRepository : credits once
    PaymentGateway <|.. PaystackGateway
```

### Prepaid calls and texts

```mermaid
classDiagram
    class prepaid {
        <<service>>
        +authorize_call() CallDecision
        +end_call() bool
        +charge_sms() SmsOutcome, kobo
    }
    class call_charging {
        <<service>>
        +charge_calls() CallChargeRun
    }
    class prepaid_rules {
        <<domain prepaid.py>>
        +affordable_seconds(available, rate) int
        +cost_of(seconds, rate) int
        +limited_call(available, rate) CallDecision, reserve
    }
    class CallDecision {
        +bool allowed
        +int max_seconds
        +CallReason reason
    }
    class PrepaidRepository {
        <<interface>>
        +lock_line(msisdn)
        +held_kobo(line_id, now) int
        +reservation(call_id)
        +add_reservation()
        +end_reservation()
        +add_sms_charge()
    }
    class CallChargeRepository {
        <<interface>>
        +uncharged_calls(limit)
        +save_charge()
        +settle_reservation(call_id)
    }
    class CatalogueRepository {
        <<interface>>
    }
    class LedgerRepository {
        <<interface>>
    }

    prepaid --> prepaid_rules
    prepaid ..> CallDecision
    prepaid --> PrepaidRepository
    prepaid --> CatalogueRepository : rates
    prepaid --> LedgerRepository
    call_charging --> CallChargeRepository
    call_charging --> CatalogueRepository : rates
    call_charging --> LedgerRepository
```

### RatelLink

```mermaid
classDiagram
    class LineActivationService {
        +activate(imsi, msisdn, speeds, voice, api_key_id)
    }
    class DataModeService {
        +set_mode(imsi, mode, speeds, api_key_id)
    }
    class LineDeactivationService {
        +deactivate(imsi, reason, api_key_id)
    }
    class SimImportService {
        +import_sim(imsi, ki, opc, api_key_id) ImportOutcome
    }
    class SimKeyStore {
        +put_if_absent()
        +get_keys(imsi) SimKeys
    }
    class IpAllocator {
        +allocate(imsi) str
        +release(imsi) bool
    }
    class AuditLog {
        +append(action, imsi, before, after, api_key_id)
    }
    class KeyProvider {
        <<interface>>
    }
    class SimKeyRepository {
        <<interface>>
        +insert_if_absent()
        +get(imsi)
    }
    class SubscriberRepository {
        <<interface>>
        +upsert_line() bool
        +set_internet_speeds() bool
        +remove_internet() bool
        +remove_line() bool
    }
    class LineStateRepository {
        <<interface>>
        +get(imsi) LineState
        +put(state)
    }
    class IpAllocationRepository {
        <<interface>>
        +claim_free() bool
        +reclaim() bool
        +release() bool
    }
    class VoiceTemplateSource {
        <<interface>>
        +ims_session() dict
    }

    SimImportService --> SimKeyStore
    SimImportService --> AuditLog
    LineActivationService --> SimKeyStore
    LineActivationService --> IpAllocator
    LineActivationService --> VoiceTemplateSource
    LineActivationService --> SubscriberRepository
    LineActivationService --> LineStateRepository
    LineActivationService --> AuditLog
    DataModeService --> SubscriberRepository
    DataModeService --> LineStateRepository
    DataModeService --> AuditLog
    LineDeactivationService --> SubscriberRepository
    LineDeactivationService --> LineStateRepository
    LineDeactivationService --> IpAllocator
    LineDeactivationService --> AuditLog
    SimKeyStore --> SimKeyRepository
    SimKeyStore --> KeyProvider : encrypts with
    IpAllocator --> IpAllocationRepository
```

Each repository interface has one MongoDB implementation in `services/ratel_link/repositories/mongo.py`.

### Meter agent

One program, three modes, each its own service on its VM.

```mermaid
classDiagram
    class Agent {
        <<data mode, 300 s>>
        +run_once(now)
    }
    class CallAgent {
        <<call mode, 60 s>>
        +run_once(now)
    }
    class GateAgent {
        <<gate mode, 30 s>>
        +run_once()
    }
    class CounterReader {
        <<interface>>
        +read() dict
    }
    class AssignmentCache {
        <<interface>>
        +refresh() bool
        +imsi_for(ue_ip) str
    }
    class MeterPoster {
        <<interface>>
        +call(batch) bool
    }
    class Spool {
        +spool(name, batch)
        +replay(deliver)
    }
    class ReadingStore {
        +load()
        +save()
    }
    class CallSource {
        <<interface>>
        +fetch(watermarks) rows
    }
    class StateStore {
        +load() CallState
        +save(state)
    }
    class BlockSource {
        <<interface>>
        +fetch() DataBlocks
    }
    class Applier {
        <<interface>>
        +apply(nft_script)
    }

    Agent --> CounterReader
    Agent --> AssignmentCache
    Agent --> MeterPoster
    Agent --> Spool
    Agent --> ReadingStore
    CallAgent --> CallSource
    CallAgent --> MeterPoster
    CallAgent --> Spool
    CallAgent --> StateStore
    GateAgent --> BlockSource
    GateAgent --> AssignmentCache : address book
    GateAgent --> Applier
```

## States

### Line states

The 15 moves allowed by `services/app/bss_lines/domain/state_machine.py`. Anything else is refused. The label
says what RatelBSS asks RatelLink for; "no call" means the network is not changed.

```mermaid
stateDiagram-v2
    [*] --> awaiting_activation : SIM sold
    awaiting_activation --> active : KYC verified and plan paid, activate
    active --> out_of_data : data used up, slow speeds or no call
    out_of_data --> active : data bought, full speeds
    active --> expired : plan ended, no call
    out_of_data --> expired : plan ended, no call
    expired --> active : plan or bundle bought, activate
    active --> suspended : staff, deactivate
    out_of_data --> suspended : staff, deactivate
    suspended --> active : staff, activate
    suspended --> out_of_data : staff, activate then slow if the plan slows
    awaiting_activation --> terminated : admin, deactivate
    active --> terminated : admin, deactivate
    out_of_data --> terminated : admin, deactivate
    expired --> terminated : admin, deactivate
    suspended --> terminated : admin, deactivate
    terminated --> [*]
```

| State | Internet | Calls and texts |
| ----- | -------- | --------------- |
| `awaiting_activation` | none | none |
| `active` | plan speeds | paid from airtime |
| `out_of_data` | slow speeds, or stopped by the data gate on core-up | paid from airtime |
| `expired` | stopped by the data gate on core-up | paid from airtime |
| `suspended` | none, off the network | none |
| `terminated` | none, off the network for good | none |

Stopping data never changes the subscriber in the core
([ADR 0016](../adr/0016-data-is-stopped-on-core-up-not-in-the-hss.md)). A suspended line returns only to the
state it had before.

### KYC

```mermaid
stateDiagram-v2
    [*] --> pending : registered
    [*] --> verified : registered by an admin
    [*] --> rejected : registered
    pending --> verified : NIN check matches, or an admin decides
    pending --> rejected : an admin decides
    rejected --> verified : an admin decides, new documents
```

A verified customer cannot be taken back to rejected until compliance says what happens to their lines
(`TODO(PRD)`). A NIN match never moves a rejected customer.

### Voucher batch and card

```mermaid
stateDiagram-v2
    [*] --> requested
    requested --> approved
    approved --> sent_to_printer : printing makes the cards
    sent_to_printer --> in_stock
    in_stock --> on_sale
    on_sale --> used : redeemed (card only)
    in_stock --> expired : card only
    on_sale --> expired : card only
    requested --> locked
    approved --> locked
    sent_to_printer --> locked
    in_stock --> locked
    on_sale --> locked
    used --> [*]
    expired --> [*]
    locked --> [*]
```

A batch takes the same path without `used` and `expired`. Cards from a RatelDesk batch exist from printing on
and move with it; used, expired and locked cards stay where they are. No job moves a card to `expired`:
whether cards expire is `TODO(PRD)`, and a card past its `expires_at` is refused at redemption.

### Payment

```mermaid
stateDiagram-v2
    [*] --> pending : row saved before the provider is called
    pending --> succeeded : provider confirms the same amount, wallet credited
    pending --> failed : reversed, amount differs, or unfinished after 24 hours
    succeeded --> [*]
    failed --> [*]
```

### Call reservation

```mermaid
stateDiagram-v2
    [*] --> open : call allowed, airtime held
    open --> ended : hang-up, hold shrinks to the cost
    open --> settled : call record charged
    ended --> settled : call record charged
    settled --> [*]
```

A reservation nobody settles stops counting against the balance 15 minutes after its limit.

### RatelLink line status

```mermaid
stateDiagram-v2
    [*] --> provisioned : keys imported
    provisioned --> active : activate
    active --> active : activate again, data full, slow or off
    active --> provisioned : deactivate
```

`barred` is in the contract but nothing sets it yet: deactivating deletes the subscriber document instead.

## Scheduled jobs

| Job | Where | When | Does |
| --- | ----- | ---- | ---- |
| `ratel-rating` | bss-app | every 5 minutes, at minute 2 of each five | Rates usage, settles pending payments, renews (if turned on), moves lines, queues data warnings |
| `ratel-calls` | bss-app | every minute, at second 30 | Charges finished calls and queues the call summary |
| `ratel-ledger-check` | bss-app | daily | Compares every wallet with the sum of its entries |
| `ratel-bss-backup` | bss-app | daily | Encrypted dump of PostgreSQL |
| `ratel-link-check-expiry` | core-cp | daily | Warns about API keys close to expiry |
| `ratel-netwatch` | core-cp, core-up, voice | every 30 seconds | Posts the VM's report |
| `ratel-customer-sms` | voice | every minute | Sends queued customer texts from 555 |
| `ratel-meter` | core-up | every 300 seconds, on the clock | Posts usage |
| `ratel-meter-calls` | voice | every 60 seconds | Posts finished calls, then lists the ones still going on |
| `ratel-gate` | core-up | every 30 seconds | Updates the blocked addresses |

The first seven are systemd timers. The last three are services that stay running and keep their own time.

## Algorithms

**VAT.** Prices include VAT. At `r` basis points, the VAT is `price * r / (10000 + r)` rounded half up to a whole
kobo, and the net is the rest, so the two always add up to the price. They are two ledger entries with one
reference. The rate is `VAT_RATE_BPS`, 7.5% until finance confirms.

**Rating** (`bss_money/domain/rating.py`). For each record, oldest first: take its bytes from the buckets valid
at its `period_start`, soonest expiry first, spilling into the next. What no bucket covers is recorded as
`uncovered_bytes`. The order in which records or buckets arrive does not change the result.

**What a line needs now** (`bss_money/domain/exhaustion.py`). Every bucket ended: `expire`. A valid bucket with
nothing left: `out_of_data`. Data left on an `out_of_data` or `expired` line: `restore`. A line that never had a
bucket is left alone.

**Call limit** (`bss_money/domain/prepaid.py`).

```
available   = balance - held by other calls
max seconds = min(available * 60 / rate per minute, 3 hours)   whole seconds
refused     = max seconds < 10
held        = max seconds * rate / 60                          rounded up to a kobo
```

Emergency and free numbers are never limited or refused. While `CALL_CHARGING_FROM` is not reached, nothing is
limited or charged.

**Address pool** (`ratel_link/domain/ip_pool.py`). A line keeps its address. A released address is held for 24 hours
before another line may have it, so a late counter reading is never billed to the wrong person. Each claim is one
atomic MongoDB operation.

**Counters** (`meter_agent`). Usage is the reading minus the last one. A smaller reading means the counter
restarted, so it counts from zero. The new reading is saved before the batch is posted: a crash can lose one
interval, never count it twice.

**Data gate** (`meter_agent/gate`). RatelBSS lists the IMSIs of lines that are `expired`, or `out_of_data` on a plan
that stops. The agent turns them into addresses and replaces the `blocked` set in one nftables step. Established
connections are dropped too, DNS and the RatelPay page still pass. `GATE_MODE` is `off` by default, `report` only
logs, and data stops only in `enforce`.

**VoLTE drop** (`network_watch/domain/registrations.py`). Red when registered phones fall to half or less of the
last hour's highest, and by at least 3. It ends at four fifths of where it fell from, or after 6 hours.

## Transactions and locks

- One request or one step is one transaction. A network call to Paystack or BIA is made with **no transaction open**.
- **Changes to one line take turns** ([ADR 0012](../adr/0012-changes-to-one-line-take-turns.md)): the line's row is
  locked (`SELECT ... FOR UPDATE`) until the end, also across the RatelLink call, which times out after 5 seconds.
- If RatelLink refuses or does not answer, nothing is stored in RatelBSS and the caller gets `502`. Every RatelLink
  operation can be repeated safely.
- Refused voucher attempts and refused sign-ins are committed, because the count of failures must survive.
- The wallet's balance is changed in one SQL statement inside the same savepoint as its ledger entry.

## Idempotency

| Operation | What makes a repeat safe |
| --------- | ------------------------ |
| Create a customer or a line | `idempotent_create`; a different request with the same key is `409` |
| Activate, suspend, reinstate, terminate | Redis for 24 hours, then the state machine refuses the second move |
| Buy a plan or bundle, post any money | unique (`line_id`, `kind`, `reference`) on the ledger |
| Start a payment | unique `idempotency_key`; credit once by the locked row and the ledger reference |
| Redeem a voucher | the card's state; the same line repeating is told it succeeded |
| Request a voucher batch, create an offer | a unique key on `voucher_batch` and `catalogue_audit` |
| Authorise a call, charge a text | unique SIP Call-ID, unique SMS centre message id |
| Post usage or calls | upsert on the natural key |
| Queue a customer text | unique `dedupe_key` |
| RatelLink operations | the same request writes the same values and audits only a real change |

## Errors

Every error has one shape, `{"error": {"code": "...", "message": "..."}}` (`services/common/errors.py`).
Rejected input is never echoed back.

| Status | Meaning |
| ------ | ------- |
| 400 `voucher_refused` | A card cannot be used, without saying why |
| 401 | No session or key, or a bad one. The reason is only in the log |
| 403 | The role may not do this, or the `X-Ratel-Desk` header is missing |
| 404 | No such record |
| 409 | The state does not allow it, the key was used for something else, or `insufficient_funds` |
| 422 | The input is not valid. Only field names are returned |
| 429 | Too many attempts or requests |
| 502 | RatelLink did not accept the change. Nothing was changed |
| 503 | A needed setting or provider is missing |

## API operations by module

All operations of `contracts/openapi.yaml`, which is the authority on their shapes.

| Module | Who calls | Operations |
| ------ | --------- | ---------- |
| `ratel_link.api` | RatelBSS, meter agent (API key) | `link_create_sim`, `link_activate_line`, `link_set_data_mode`, `link_set_router_mode`, `link_deactivate_line`, `link_get_line`, `link_list_assignments` |
| `meter_api.api` | Meter agents (API key) | `meter_ingest_usage`, `meter_get_usage`, `meter_ingest_calls`, `meter_replace_live_calls`, `meter_get_calls` |
| `bss_lines.api.data_gate` | Gate agent (API key) | `meter_get_data_blocks` |
| `bss_lines.api.staff` | RatelDesk | `bss_staff_login`, `bss_staff_logout`, `bss_staff_me` |
| `bss_lines.api.staff_accounts` ([ADR 0020](../adr/0020-staff-accounts-managed-in-rateldesk.md)) | RatelDesk | `bss_staff_set_password`, `bss_list_staff`, `bss_create_staff`, `bss_set_staff_access`, `bss_reset_staff_password` |
| `bss_money.api.audit_log` (merges the histories of both modules) | RatelDesk | `bss_list_audit` |
| `bss_money.api.call_health` ([ADR 0021](../adr/0021-the-noc-sees-every-call.md), [0022](../adr/0022-calls-going-on-now.md)) | RatelDesk | `bss_get_network_calls_summary`, `bss_list_network_calls`, `bss_get_live_calls` |
| `bss_money.api.call_records` ([ADR 0023](../adr/0023-call-records-with-their-carrier-cost-and-an-export.md)) | RatelDesk | `bss_list_call_records`, `bss_get_call_records_summary`, `bss_export_call_records` |
| `bss_money.api.complimentary` | RatelDesk | `bss_grant_data` |
| `bss_lines.api.interconnect` | RatelDesk and the voice gateway | `bss_get_line_interconnect`, `bss_set_line_interconnect`, `bss_check_interconnect` |
| `bss_lines.api.desk`, `desk_reads` | RatelDesk | `bss_create_customer`, `bss_list_customers`, `bss_get_customer`, `bss_list_plans`, `bss_list_stock_sims`, `bss_list_stock_numbers`, `bss_create_line`, `bss_list_lines`, `bss_get_line`, `bss_get_line_history` |
| `bss_lines.api.kyc`, `nin_check`, `reports` | RatelDesk | `bss_decide_kyc`, `bss_get_customer_history`, `bss_check_nin`, `bss_ncc_kyc_report` |
| `bss_lines.api.lines` | RatelDesk | `bss_activate_line`, `bss_set_line_router_mode`, `bss_change_line_plan`, `bss_get_desk_renewal`, `bss_set_desk_renewal`, `bss_suspend_line`, `bss_reinstate_line`, `bss_terminate_line`, `bss_get_line_network` |
| `bss_lines.api.stock` | RatelDesk | `desk_sim_stock_summary`, `desk_list_sim_batches`, `desk_import_sims`, `desk_number_inventory`, `desk_import_numbers` |
| `bss_money.api.desk` | RatelDesk | `bss_get_line_usage`, `bss_get_line_calls`, `bss_get_line_wallet`, `bss_get_line_receipts`, `bss_get_line_allowance`, `bss_list_ledger`, `bss_wallet_summary`, `bss_dashboard` |
| `bss_money.api.purchases` | RatelDesk | `bss_buy_offer` |
| `bss_money.api.catalogue` | RatelDesk | `desk_get_catalogue`, `desk_create_offer`, `desk_retire_offer`, `desk_update_catalogue_settings`, `desk_get_voice_tariffs`, `desk_change_voice_tariffs`, `desk_list_catalogue_audit` |
| `bss_money.api.voucher_batches` | RatelDesk | `desk_list_voucher_batches`, `desk_request_voucher_batch`, `desk_advance_voucher_batch`, `desk_print_voucher_batch`, `desk_lock_voucher_batch`, `desk_lookup_voucher`, `desk_lock_voucher` |
| `bss_money.api.vouchers`, `payments` | RatelPay, voice VM | `bss_redeem_voucher`, `bss_start_payment`, `bss_get_payment`, `bss_paystack_webhook` (Paystack) |
| `bss_money.api.lte_pay` | Dedicated RatelPay host | `bss_lte_offers`, `bss_lte_checkout`, `bss_lte_order_status`, `bss_opay_webhook` |
| `bss_money.api.bundles`, `pay_lines` | Voice VM | `bss_list_bundles`, `bss_get_airtime_options`, `bss_get_line_balance_by_number`, `bss_set_phone_renewal`, `bss_buy_bundle_by_number`, `bss_list_customer_sms`, `bss_mark_customer_sms_sent`, `bss_authorize_call`, `bss_end_call`, `bss_charge_sms` |
| `bss_money.api.attachments` | core-cp connection observer | `network_confirm_connections` |
| `network_watch.api` | `netwatch`; RatelDesk | `network_post_report`, `bss_get_network` |

## Known gaps

Found while writing this page. None is fixed here.

| Gap | Where |
| --- | ----- |
| The line page's network check still expects an expired line, or one out of data on a plan that stops, to have no data APN. Since [ADR 0016](../adr/0016-data-is-stopped-on-core-up-not-in-the-hss.md) they keep it, so the page reports "internet on" for a line that is right | `services/app/bss_lines/domain/network_check.py` |
| `line.expires_at` is returned by the API but nothing writes it | `services/app/bss_lines/models/lines.py` |
| `customer.blocked` is shown but stops nothing (`TODO(PRD)`) | `services/app/bss_lines/services/line_sales.py` |
| Number state `quarantined` and line status `barred` exist but nothing sets them | stock, RatelLink |
| The `*123#` menu's recharge option still asks for the older 20-digit card number and 14-digit PIN. Newer cards have one 16-digit PIN and say SMS only ([ADR 0015](../adr/0015-recharge-cards-have-one-16-digit-pin.md)) | `network/voice/ussd/ussd_as.py` |
| The permission `view_device_location` exists but no operation uses it yet | `services/app/bss_lines/domain/staff.py` |
| A purchase made during a call can spend airtime the call has reserved ([ADR 0013](../adr/0013-prepaid-calls-and-sms-authorised-by-bss-app.md)) | `services/app/bss_money/services/purchase.py` |
