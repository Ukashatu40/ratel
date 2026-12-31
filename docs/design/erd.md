# Entity relationship diagrams

One diagram per database we own, not per service: a service without its own database has no ERD.

| Service | Stores its data in | Diagram |
| ------- | ------------------ | ------- |
| RatelBSS, with RatelDesk, RatelPay and the Network page | PostgreSQL on bss-app, 34 tables | [ratelbss.dbml](ratelbss.dbml) |
| RatelMeter | The **same** PostgreSQL: `usage_record` and `call_record`. RatelBSS's rating and charging tables have foreign keys to them, so they cannot be drawn apart. Its agents keep files only (spool, last reading) | [ratelbss.dbml](ratelbss.dbml), group `metering` |
| RatelLink | MongoDB on core-cp, database `ratel_link`, 5 collections | [ratellink.dbml](ratellink.dbml) |
| LTE core (Open5GS) | MongoDB on core-cp, database `open5gs`. Open5GS's own design | [subscribers](#ratellink-mongodb-on-core-cp), only what RatelLink writes |
| Voice (Kamailio IMS) | MySQL on the voice VM. Kamailio's own design | [Call rows](#voice-mysql-on-the-voice-vm), only what we read |
| `netwatch` | Nothing. Its reports are kept by RatelBSS | group `network` |

## See the full diagram

1. Open [dbdiagram.io/d](https://dbdiagram.io/d).
2. Copy all of [ratelbss.dbml](ratelbss.dbml), or [ratellink.dbml](ratellink.dbml), and paste it in the editor
   on the left. To see one area, such as metering, hide the other table groups there.

`ratelbss.dbml` has every column, type, default, key, index and check, in six coloured groups. It is
generated from the SQLAlchemy models, so do not edit it by hand:

```bash
python scripts/docs/generate_dbml.py
```

`tests/tooling/test_design_docs.py` fails when a migration changes a table and the file was not
generated again. The diagrams below show only the keys and the columns that carry a rule.

## Overview

`line` is the centre: a customer, a SIM, a number and a plan become a line, and money, usage and
messages belong to a line.

```mermaid
erDiagram
    customer ||--o{ line : owns
    sim ||--o{ line : "is used by"
    number ||--o{ line : "is given to"
    plan ||--o{ line : "is chosen for"
    line ||--o| wallet : has
    wallet ||--o{ ledger_entry : "is the sum of"
    line ||--o{ allowance_bucket : "may still use"
    line ||--o{ payment : "is topped up by"
    line |o--o{ voucher : redeems
    line ||--o{ line_audit : "is audited by"
    line ||--o| welcome_window : "reserves welcome data until first connection"
    line ||--o{ customer_sms : "is told by"
    usage_record ||--o| usage_rating : "is rated once"
    line ||--o{ usage_rating : "is billed for"
    call_record ||--o| call_charge : "is charged once"
    call_record ||--o| call_rating : "is rated once"
    line |o--o{ call_charge : pays
```

## Customers and lines

```mermaid
erDiagram
    customer ||--o{ customer_audit : "history"
    customer ||--o| customer_nimc_record : "matched NIN"
    customer ||--o{ line : owns
    sim ||--o{ line : "iccid"
    number ||--o{ line : "msisdn"
    plan ||--o{ line : "plan_id"
    line ||--o{ line_audit : "state changes"
    line ||--o{ customer_sms : "outbox"

    customer {
        int customer_id PK
        varchar name
        varchar id_type "demo value NIN"
        varchar id_number "NIN"
        date date_of_birth "needed for the NIN check"
        varchar kyc_status "pending, verified, rejected"
        bool blocked "stored, not enforced yet"
    }
    customer_nimc_record {
        int customer_id PK,FK
        date date_of_birth
        text photo "base64"
        varchar source "bia"
        timestamptz matched_at
    }
    customer_audit {
        int id PK
        int customer_id FK
        varchar action "registered, nin_checked, kyc_verified, kyc_rejected"
        varchar actor "staff or bia"
        varchar reason
    }
    sim {
        varchar iccid PK
        varchar imsi UK
        varchar batch
        varchar state "in_stock, in_use, retired"
    }
    number {
        varchar msisdn PK
        varchar state "available, in_use, quarantined"
    }
    plan {
        int plan_id PK
        bigint price_kobo
        int validity_days
        bigint data_bytes
        varchar on_exhaustion "slow or stop"
        varchar state "on_sale, retired"
    }
    line {
        int line_id PK
        int customer_id FK
        varchar iccid FK
        varchar imsi "copied from the SIM"
        varchar msisdn FK
        int plan_id FK
        varchar state "one of six"
        varchar state_before_suspension
    }
    line |o--o| interconnect_access : "can make off-net calls"
    interconnect_access {
        varchar msisdn PK
        int line_id FK
        boolean enabled
        int version
    }
    line_audit {
        int id PK
        int line_id FK
        varchar from_state
        varchar to_state
        varchar actor
        varchar reason
    }
    customer_sms {
        int sms_id PK
        int line_id FK
        varchar dedupe_key UK "each text once"
        timestamptz sent_at "empty until sent"
    }
```

- `bundle` (data bundles) and `idempotent_create` (which `Idempotency-Key` created which customer or
  line) stand alone: no foreign key points to them. `allowance_bucket.source_id` names a plan or a
  bundle depending on `source_kind`, which a foreign key cannot say.
- A SIM and a number may appear on more than one line row over time. That one is used by only one live
  line is kept by its `state`: selling claims it in one statement that only one caller can win
  (`services/app/bss_lines/services/line_sales.py`).
- Nothing writes `line.expires_at` today, so it is always empty. When a line expires is decided by the
  `valid_to` of its allowance buckets (`services/app/bss_money/domain/exhaustion.py`).
- After a termination the SIM is `retired` and the number stays `in_use`: how long it is quarantined is
  compliance's decision, still open (`TODO`, [PRODUCT_RULES.md](../PRODUCT_RULES.md), open decision 4).

## Money

```mermaid
erDiagram
    line ||--o| wallet : has
    wallet ||--o{ ledger_entry : "sum of"
    line ||--o{ allowance_bucket : has
    ledger_entry ||--o| allowance_receipt : identifies
    allowance_bucket ||--o| allowance_receipt : supplies
    allowance_bucket ||--o| complimentary_grant : identifies
    staff_user ||--o{ complimentary_grant : approves
    complimentary_grant {
        varchar request_key PK
        bigint bucket_id FK
        int staff_id FK
        varchar offer_name
        varchar reason
    }
    allowance_receipt {
        bigint entry_id PK,FK
        bigint bucket_id UK,FK
        varchar offer_name
    }
    line ||--o{ payment : "paid for"
    line ||--o{ call_reservation : holds
    line |o--o{ sms_charge : pays
    line |o--o{ call_charge : pays
    line ||--o{ usage_rating : "rated for"
    usage_record ||--o| usage_rating : "rated once"
    call_record ||--o| call_charge : "charged once"
    call_record ||--o| call_rating : "rated once"

    wallet {
        int line_id PK,FK
        bigint balance_kobo
    }
    ledger_entry {
        bigint entry_id PK
        int line_id FK "unique with kind and reference"
        bigint amount_kobo "plus in, minus out, never 0"
        varchar kind "top_up, purchase, vat, call, sms, correction"
        varchar reference
    }
    allowance_bucket {
        bigint bucket_id PK
        int line_id FK
        varchar source_kind "plan or bundle"
        int source_id
        bigint data_bytes_total
        bigint data_bytes_used
        timestamptz valid_to
    }
    payment {
        bigint payment_id PK
        varchar public_id UK
        int line_id FK
        varchar provider_ref UK
        varchar idempotency_key UK
        bigint amount_kobo
        varchar status "pending, succeeded, failed"
        timestamptz credited_at
    }
    call_reservation {
        bigint reservation_id PK
        varchar call_id UK
        int line_id FK
        int max_seconds
        bigint reserved_kobo
        varchar state "open, ended, settled"
        timestamptz expires_at
    }
    call_charge {
        bigint call_record_id PK,FK
        int line_id FK "empty if not our line"
        int seconds
        bool on_net
        bigint charged_kobo
        bigint uncovered_kobo
    }
    call_rating {
        bigint call_record_id PK,FK
        int seconds
        bigint rate_kobo_per_min "0 when nobody pays"
        bigint rated_kobo "no money moves"
        int tariff_revision "empty: the settings' own rates"
    }
    sms_charge {
        bigint sms_charge_id PK
        varchar message_id UK
        int line_id FK "empty if not our line"
        varchar outcome
        bigint charged_kobo
    }
    usage_rating {
        bigint usage_record_id PK,FK
        int line_id FK
        bigint deducted_bytes
        bigint uncovered_bytes
    }
```

- Three tables stand alone, including `voice_tariff_event` (append-only voice rates and start times), `catalogue_setting` (exactly one row: airtime limits, call and SMS rates, the
  voucher values) and `catalogue_audit` (every catalogue change, append only by convention).
- A new purchase or welcome credit links to its exact bucket in the same transaction.
  `allowance_receipt` keeps the original name even after a catalogue edit. A historical
  charge without this link shows only confirmed financial details in RatelDesk.
- `ledger_entry` refuses `UPDATE`, `DELETE` and `TRUNCATE` by database triggers
  ([ADR 0009](../adr/0009-ledger-append-only-in-the-database.md)). DBML cannot draw a trigger, so the
  diagram does not show them.
- A wallet row is created with the line's first ledger entry.

## Vouchers

```mermaid
erDiagram
    voucher_batch ||..o{ voucher : "name = batch, no foreign key"
    voucher_batch |o--o{ voucher_event : "steps on a batch"
    voucher |o--o{ voucher_event : "steps on a card"
    line |o--o{ voucher : "used by"

    voucher_batch {
        bigint batch_id PK
        varchar name UK "V-00007"
        bigint face_value_kobo
        int card_count "1 to 240"
        varchar state
        varchar requested_by
        varchar approved_by
        varchar printed_by
        varchar idempotency_key UK
    }
    voucher {
        bigint voucher_id PK
        varchar card_number UK "20 digits, the serial"
        varchar pin_hash "scrypt"
        varchar pin_lookup UK "HMAC, finds a card by its PIN"
        bigint face_value_kobo
        varchar state
        varchar batch
        int used_by_line_id FK
        timestamptz used_at
    }
    voucher_event {
        bigint event_id PK
        bigint batch_id FK
        bigint voucher_id FK
        varchar actor
        varchar action
        varchar reason
    }
```

`voucher_attempt` (failures per card number) and `voucher_pin_attempt` (failures per phone number) stand
alone on purpose: what was typed may belong to no card and no line. Cards made with the command line
tool have a `batch` name with no `voucher_batch` row.

## Metering, staff and network

```mermaid
erDiagram
    staff_user ||--o{ staff_session : "signed in"
    staff_user |o--o{ desk_audit : "account changed"
    usage_record {
        bigint id PK
        varchar imsi "unique with period_start"
        timestamptz period_start
        timestamptz period_end
        bigint bytes_up
        bigint bytes_down
    }
    call_record {
        bigint id PK
        varchar call_id UK "the SIP Call-ID"
        varchar from_msisdn
        varchar to_msisdn
        timestamptz started_at
        timestamptz answered_at
        timestamptz ended_at
        varchar end_reason "one of six"
        smallint sip_code "the network's own code, may be null"
        varchar route_attempts "carriers tried, in order, with their codes; null on-net"
        varchar route "the carrier that carried or ended the call; null on-net"
    }
    live_call {
        varchar call_id PK "going on now, no history"
        varchar from_msisdn
        varchar to_msisdn
        timestamptz started_at
        timestamptz answered_at
    }
    live_call_report {
        smallint id PK "always 1"
        timestamptz taken_at
        timestamptz received_at
    }
    staff_user {
        int staff_id PK
        varchar email UK
        varchar role "agent, admin, noc, auditor"
        varchar password_hash "scrypt"
        bool active
        int failed_logins
        timestamptz locked_until
        varchar setup_code_hash UK "SHA-256, one use"
        timestamptz setup_code_expires_at
        timestamptz last_sign_in_at
    }
    desk_audit {
        int id PK
        varchar area "staff, stock or report"
        varchar action
        varchar actor
        int staff_id FK "the account changed, staff only"
        varchar reason
        varchar detail
        varchar request_key UK "Idempotency-Key"
        varchar request_hash
    }
    staff_session {
        int session_id PK
        varchar token_hash UK "SHA-256"
        int staff_id FK
        timestamptz expires_at
        timestamptz last_seen_at
    }
    network_report {
        varchar host PK "core-cp, core-up, voice"
        timestamptz taken_at
        timestamptz received_at
        text body "JSON"
    }
    network_enb {
        varchar address PK
        bool up
        timestamptz since
        timestamptz last_seen
    }
```

`usage_record` and `call_record` have no foreign key to `line`. The meter knows an IMSI or a phone number,
not a line, and a record must be kept even when no line matches. RatelBSS joins them when it rates or
charges: `usage_record.imsi = line.imsi`, and a number in its national form `= line.msisdn`.

## Rules the database keeps by itself

| Rule | How |
| ---- | --- |
| A usage interval is stored once | unique (`imsi`, `period_start`) on `usage_record` |
| A call is stored once | unique `call_id` on `call_record` |
| A usage record is rated once, a call is charged once and rated once | the record's id is the primary key of `usage_rating`, `call_charge` and `call_rating` |
| One money movement per business event | unique (`line_id`, `kind`, `reference`) on `ledger_entry` |
| The ledger is never changed | triggers on `ledger_entry` |
| The history of staff accounts, imports and reports is never changed | trigger on `desk_audit` |
| A payment is credited exactly when it succeeded | check `credited_iff_succeeded` on `payment` |
| A used card says who used it and when | check `used_has_user` on `voucher` |
| A bucket never gives more than it holds | check `used_within_total` on `allowance_bucket` |
| A text to the SMS centre is charged once | unique `message_id` on `sms_charge` |
| A customer text is queued once | unique `dedupe_key` on `customer_sms` |
| A line with money, usage or history is never deleted | foreign keys with `ON DELETE RESTRICT` |
| Deleting a staff account ends its sessions | `staff_session` is the only `ON DELETE CASCADE` |

Conventions (names, types, migrations): [DATABASE_AND_MIGRATIONS.md](../DATABASE_AND_MIGRATIONS.md).

## Personal data

`customer`, `customer_nimc_record`, `customer_audit`, `customer_sms`, `usage_record`, `call_record`, `live_call` and
`voucher_pin_attempt` describe a person. `line`, `sim` and `number` identify one through the phone
number. Who may see what is in [data-flow.md](data-flow.md#personal-data). How long each is kept is not
decided (`TODO` compliance, [PRODUCT_RULES.md](../PRODUCT_RULES.md), open decision 5).

## RatelLink: MongoDB on core-cp

Two databases on the same server, which answers on the local host only. MongoDB has no foreign keys; the
lines below are the shared `imsi`.

```mermaid
erDiagram
    sim_key ||--o| line_state : imsi
    sim_key ||--o| ip_allocation : imsi
    sim_key ||--o| attach_ip_allocation : imsi
    sim_key ||--o| subscribers : imsi
    api_key ||--o{ audit_log : "made the change"

    sim_key {
        string imsi UK
        object ki "encrypted envelope"
        object opc "encrypted envelope"
        date created_at
    }
    line_state {
        string imsi UK
        string status "provisioned, active, barred"
        string msisdn
        array apns
        string ue_ip
        string data_mode "full, slow, off"
        boolean router_mode "ADR 0019"
        string attach_ip
        date updated_at
    }
    ip_allocation {
        string ue_ip UK
        string imsi UK
        string state "active, released"
        date allocated_at
        date released_at "held 24 hours"
    }
    attach_ip_allocation {
        string ue_ip UK
        string imsi UK
        string state "active, released"
        date allocated_at
        date released_at "held 24 hours"
    }
    api_key {
        string api_key_id UK
        string system_name
        string status
        array generations "hashes only"
    }
    audit_log {
        date at
        string api_key_id
        string action
        string imsi
        object before
        object after
    }
    subscribers {
        string imsi UK
        object security "keys in plain text, HSS fields"
        array slice "attach (router lines), data and ims sessions"
        object ambr "speeds"
    }
```

- `sim_key`, `line_state`, `ip_allocation`, `attach_ip_allocation`, `api_key` and `audit_log` are in the `ratel_link`
  database. `attach_ip_allocation` holds router lines' attach-only addresses (ADR 0019).
- `subscribers` is in the `open5gs` database and belongs to RatelCore. RatelLink is its only writer, changes
  named fields only, and deletes a document only when a line is deactivated.
- Ki and OPc are encrypted in `sim_key` ([ADR 0006](../adr/0006-ki-opc-encryption-at-rest.md)). Open5GS needs
  them in plain text in `subscribers`, so a backup of that database must be encrypted before it leaves
  core-cp ([SECURITY_AND_PRIVACY.md](../SECURITY_AND_PRIVACY.md)).

## Voice: MySQL on the voice VM

Kamailio makes these tables and most of their columns. We added three columns to its two accounting tables and read
them for call records; we write nothing. Everything else in that MySQL belongs to the IMS.

```mermaid
erDiagram
    acc {
        int id PK "the agent remembers the last one read"
        varchar method "INVITE or BYE"
        varchar sip_code
        varchar callid "the SIP Call-ID"
        varchar from_tag
        datetime time "the final reply"
        varchar from_user "added by us"
        varchar to_user "added by us"
        int start_ts "added by us, when it arrived"
    }
    missed_calls {
        int id PK
        varchar callid
        varchar sip_code "why it failed"
        varchar from_user "added by us"
        varchar to_user "added by us"
        int start_ts "added by us"
    }
```

`acc` has the answered calls and their ends, `missed_calls` the ones that failed. The call agent joins them into one
`call_record` per Call-ID ([call-record-agreement.md](../call-record-agreement.md)).
