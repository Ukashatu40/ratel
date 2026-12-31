# Sequence diagrams

The main flows step by step, as the code does them. A dashed arrow is an answer. `alt` shows the other
outcomes. Operation names are those of `contracts/openapi.yaml`.

| Area | Diagrams |
| ---- | -------- |
| Staff and sales | [1 Sign in](#1-staff-sign-in), [2 Register and check a NIN](#2-register-a-customer-and-check-the-nin), [3 Sell and activate](#3-sell-a-line-and-activate-it), [4 Phone attaches](#4-the-phone-attaches) |
| Data | [5 Buy a plan or bundle](#5-buy-a-plan-or-bundle-and-get-data-back), [6 Metering](#6-metering-data), [7 Rating](#7-rating), [8 Data gate](#8-data-gate) |
| Airtime | [9 Print vouchers](#9-request-approve-and-print-vouchers), [10 Redeem a voucher](#10-redeem-a-voucher), [11 Pay with Paystack](#11-pay-with-paystack) |
| Calls and texts | [12 Prepaid call](#12-a-prepaid-call), [13 Text](#13-a-text-from-a-phone), [14 Texts to customers](#14-texts-to-customers) |
| Care and network | [15 Suspend, reinstate, terminate](#15-suspend-reinstate-and-terminate), [16 Network page](#16-the-network-page) |

## 1. Staff sign-in

`bss_staff_login`

```mermaid
sequenceDiagram
    actor S as Staff
    participant D as RatelDesk
    participant A as RatelBSS
    participant DB as PostgreSQL

    S->>D: email and password
    D->>A: POST /v1/auth/login
    A->>DB: find the account
    Note over A: No such account: check a decoy hash,<br/>so the answer takes as long
    alt wrong password, locked or inactive
        A->>DB: count the failure, lock 15 minutes at the fifth
        A-->>D: 401, always the same words
    else right
        A->>DB: reset the count, store the SHA-256 of a new token
        A-->>D: cookie (HttpOnly, Secure, SameSite=Strict)
        D-->>S: dashboard for the role
    end
    Note over D,A: Every request: the session is at most 8 hours old and 30 minutes idle.<br/>Changes also need the X-Ratel-Desk header and the role's permission
```

## 2. Register a customer and check the NIN

`bss_create_customer`, `bss_check_nin`

```mermaid
sequenceDiagram
    actor S as Agent
    participant A as RatelBSS
    participant DB as PostgreSQL
    participant B as BIA (NIMC data)

    S->>A: POST /v1/customers (name, NIN, date of birth)
    A->>DB: customer pending, audit "registered"
    A-->>S: 201 customer
    S->>A: POST /v1/customers/{id}/nin-check
    A->>DB: read the customer and the last check
    alt no date of birth, not a NIN, or checked under 10 minutes ago
        A-->>S: no_dob, not_a_nin or too_soon, BIA is not asked
    else
        Note over A,DB: No transaction is open while BIA is asked
        A->>B: the NIN, over HTTPS
        B-->>A: NIMC's identity, or no match
        Note over A,B: No match is asked once more
        A->>DB: audit "nin_checked" with the outcome only
        opt name and date of birth match
            A->>DB: keep the NIMC record, pending becomes verified (by "bia")
        end
        A-->>S: outcome and KYC status, never NIMC's details
    end
    Note over S,A: No match: an admin decides with the documents (bss_decide_kyc)
```

The NIN leaves Ratelplus here. Without `BIA_API_KEY` the check answers 503 and the manual decision still works.

## 3. Sell a line and activate it

`bss_create_line`, `bss_buy_offer`, `bss_activate_line`

```mermaid
sequenceDiagram
    actor S as Agent
    participant A as RatelBSS
    participant DB as PostgreSQL
    participant R as Redis
    participant L as RatelLink
    participant M as MongoDB

    S->>A: POST /v1/lines (customer, ICCID, number, plan)
    A->>DB: claim the SIM and the number, or 409
    A->>DB: line awaiting_activation
    A-->>S: 201 line
    Note over S,A: The customer tops up (10 or 11) and the agent buys the plan (5)
    S->>A: POST /v1/lines/{id}/activate (Idempotency-Key)
    A->>R: this key done before?
    A->>DB: lock the line
    Note over A: KYC verified, move allowed, plan paid? Otherwise refused
    A->>L: POST /v1/lines/{imsi}/activate (number, speeds, voice)
    L->>M: decrypt Ki and OPc, give the line its address
    L->>M: write the subscriber, line_state, audit_log
    L-->>A: 200
    alt RatelLink fails or takes over 5 seconds
        A-->>S: 502, nothing was changed in RatelBSS
    else
        A->>DB: active, audit, welcome text queued
        A->>R: keep the answer 24 hours
        A-->>S: active
    end
```

After a 502 the line may already be set up in RatelLink. Trying again writes the same values.

## 4. The phone attaches

Standard LTE, done by RatelCore and the IMS on the voice VM. RatelBSS and RatelLink take no part.

```mermaid
sequenceDiagram
    participant P as Phone
    participant E as eNodeB
    participant C as MME and HSS (core-cp)
    participant U as SGW-U and UPF (core-up)
    participant V as IMS (voice VM)

    P->>E: attach
    E->>C: attach request (S1-MME)
    C->>C: check the SIM with the keys RatelLink wrote
    C-->>P: authentication and security
    C->>U: data session, with the fixed address and plan speeds
    C->>U: ims session
    C-->>P: attach accepted
    P->>V: SIP REGISTER over the ims session
    V->>C: check the SIM (Diameter Cx)
    V-->>P: registered, the phone shows VoLTE
    P->>U: internet traffic, counted on ogstun
```

A change RatelLink writes (number, speeds) reaches the phone at its next attach.

## 5. Buy a plan or bundle and get data back

`bss_buy_offer` in RatelDesk, `bss_buy_bundle_by_number` from 555 or the balance page.

```mermaid
sequenceDiagram
    actor C as Customer or agent
    participant A as RatelBSS
    participant DB as PostgreSQL
    participant L as RatelLink

    C->>A: buy (line, offer, Idempotency-Key)
    A->>DB: lock the line
    Note over A: In service or awaiting activation, offer on sale, price above zero
    alt airtime under the price
        A-->>C: 409 insufficient_funds and how much is missing
    else
        A->>DB: ledger purchase (net) and vat, one reference
        A->>DB: allowance bucket, balance reduced
        Note over A,DB: one transaction
        opt the line was out_of_data or expired
            A->>DB: lock the line again
            A->>L: full speeds, or activate
            A->>DB: active
            Note over A,L: If this fails the purchase stands<br/>and the next rating run tries again
        end
        A-->>C: new balance and end date
    end
```

## 6. Metering data

`link_list_assignments`, `meter_ingest_usage`

```mermaid
sequenceDiagram
    participant N as nftables counters (core-up)
    participant G as Meter agent
    participant L as RatelLink
    participant F as Disk
    participant M as RatelMeter API
    participant DB as PostgreSQL

    loop every 300 seconds, on the clock
        G->>N: bytes per address, up and down
        G->>L: GET /v1/assignments (address to IMSI)
        G->>G: minus the last reading, address becomes IMSI
        G->>F: save the new reading
        G->>M: POST /v1/usage
        alt accepted
            M->>DB: upsert on IMSI and period start
            M-->>G: 200
        else not reachable
            G->>F: spool the batch
        end
        G->>M: spooled batches, oldest first
    end
```

An address with no line is logged as a count only. Posting a batch twice changes nothing.

## 7. Rating

`ratel-rating`, every 5 minutes. One transaction per line, so one line's failure does not stop the others.

```mermaid
sequenceDiagram
    participant T as Timer
    participant J as Rating job
    participant DB as PostgreSQL
    participant P as Paystack
    participant L as RatelLink

    T->>J: start
    loop each line with unrated usage
        J->>DB: lock the line, read its records and buckets
        J->>DB: take the bytes, soonest expiry first, one usage_rating per record
    end
    J->>P: verify payments still pending
    J->>DB: credit those that succeeded
    opt RATING_AUTO_RENEW is on
        J->>DB: renew ended plans the airtime covers
    end
    loop each line in service
        J->>J: expired, out of data, or data again?
        opt something changes
            J->>L: slow speeds, full speeds, activate, or nothing
            J->>DB: new state and audit
        end
    end
    J->>DB: queue data_low, data_finished, plan_ending, plan_ended texts
```

## 8. Data gate

How data really stops for an expired line, or an out-of-data line on a plan that stops.
`meter_get_data_blocks`

```mermaid
sequenceDiagram
    participant G as Gate agent (core-up)
    participant A as RatelBSS
    participant L as RatelLink
    participant N as nftables
    actor P as Phone

    loop every 30 seconds
        G->>A: GET /v1/data-blocks
        A-->>G: IMSIs whose internet must stop
        G->>L: GET /v1/assignments
        L-->>G: their addresses
        opt the set changed
            G->>N: replace the blocked set in one step
        end
    end
    P->>N: internet traffic
    N--xP: dropped, except DNS and the RatelPay page
    Note over G,N: If RatelBSS or RatelLink is silent, the last set stays.<br/>Calls and texts never pass this gate
```

## 9. Request, approve and print vouchers

`desk_request_voucher_batch`, `desk_advance_voucher_batch`, `desk_print_voucher_batch`

```mermaid
sequenceDiagram
    actor R as Admin
    participant A as RatelBSS
    participant DB as PostgreSQL

    R->>A: request (value, 1 to 240 cards)
    A->>DB: batch requested, event
    R->>A: advance to approved
    R->>A: print
    Note over A: Only once, and only with VOUCHER_PIN_KEY set
    A->>A: make the 16-digit PINs
    A->>DB: serial, scrypt hash and HMAC of each PIN, never the PIN
    A->>DB: batch and cards sent_to_printer, event
    A-->>R: the PDF, the only copy of the PINs
    R->>A: advance to in_stock, then on_sale
    Note over R,A: A lost PDF cannot be printed again: lock the batch and make a new one
```

One admin may take every step. Each step is recorded with who took it and why
([runbook](../runbooks/voucher-batches.md)).

## 10. Redeem a voucher

`bss_redeem_voucher`, from a text to 555 or the RatelPay page.

```mermaid
sequenceDiagram
    actor C as Customer
    participant V as 555 or RatelPay
    participant A as RatelBSS
    participant DB as PostgreSQL

    C->>V: PIN (and number on the page)
    V->>A: POST /v1/pay/vouchers/redeem
    alt a digit is mistyped
        A-->>V: 422, not counted as a try
    else
        A->>DB: lock the failure count of this number
        alt 5 failures in the last hour
            A-->>V: 429 with the waiting time
        else
            A->>DB: find the card by the PIN's HMAC, lock it, check the hash
            alt wrong, not on sale, used by another line or expired
                A->>DB: count the failure
                A-->>V: 400 voucher_refused, the same words for every reason
            else on sale
                A->>DB: card used, ledger top_up, balance, one transaction
                A-->>V: amount and new balance
            end
        end
    end
    V-->>C: result
```

## 11. Pay with Paystack

`bss_start_payment`, `bss_paystack_webhook`, `bss_get_payment`. Card details never reach Ratelplus. The card form
on the RatelPay page is switched off for now; the 555 "BUY" text still sends a payment link.

```mermaid
sequenceDiagram
    actor C as Customer
    participant V as 555 or RatelPay
    participant A as RatelBSS
    participant DB as PostgreSQL
    participant P as Paystack

    C->>V: amount
    V->>A: POST /v1/pay/payments (Idempotency-Key)
    A->>DB: payment pending, committed first
    A->>P: initialize
    P-->>A: checkout address
    A-->>V: checkout address
    C->>P: pays on Paystack's page
    par Paystack tells us
        P->>A: webhook
        Note over A: signature checked<br/>on the raw bytes
    and the page asks
        V->>A: GET /v1/pay/payments/{id}
    and the rating job asks
        A->>DB: payments still pending
    end
    A->>P: verify the reference
    P-->>A: status, amount, currency
    alt success, same amount and currency
        A->>DB: lock the payment, ledger top_up, succeeded
        Note over A,DB: Whoever comes first credits.<br/>The others find it done
    else different amount, reversed, or unfinished after 24 hours
        A->>DB: failed, nothing credited
    end
```

## 12. A prepaid call

`bss_authorize_call`, `bss_end_call`, `meter_ingest_calls`
([ADR 0013](../adr/0013-prepaid-calls-and-sms-authorised-by-bss-app.md))

```mermaid
sequenceDiagram
    participant P as Caller's phone
    participant S as P-CSCF (voice VM)
    participant U as 555 service
    participant A as RatelBSS
    participant DB as PostgreSQL
    participant G as Call agent

    P->>S: INVITE
    S->>U: may this call start?
    U->>A: POST /v1/pay/calls/authorize
    A->>DB: lock the line, balance minus what is held
    alt under 10 seconds of airtime
        A-->>S: refused
        S-->>P: 402
    else
        A->>DB: hold the airtime for the longest call
        A-->>S: allowed, at most N seconds
        S->>P: call goes on, ended by the P-CSCF at N seconds
        P->>S: BYE
        S->>U: it ended
        U->>A: POST /v1/pay/calls/end
        A->>DB: the hold shrinks to the cost
    end
    Note over S,U: RatelBSS silent:<br/>allowed for 2 minutes
    loop every 60 seconds
        G->>A: POST /v1/calls (from the S-CSCF's records)
        A->>DB: call record, upsert on the Call-ID
    end
    loop every minute
        A->>DB: charge: ledger call, reservation settled, summary text queued
    end
```

The charge comes from the call record, not from the limit given at the start.

## 13. A text from a phone

`bss_charge_sms`

```mermaid
sequenceDiagram
    participant P as Sender's phone
    participant M as SMS centre (voice VM)
    participant U as 555 service
    participant A as RatelBSS
    participant DB as PostgreSQL
    participant R as Receiver's phone

    P->>M: text
    M->>U: may it be sent?
    U->>A: POST /v1/pay/sms/charge (message id)
    A->>DB: lock the line, seen this message id?
    alt no airtime, other network or line not in service
        A-->>M: do not send, with the reason
        M-->>P: refused
    else
        A->>DB: ledger sms and sms_charge, once per message id
        A-->>M: send
        M->>R: deliver, kept up to 72 hours if the phone is off
    end
    Note over M,A: Texts to 555 are free. RatelBSS silent: the text is sent unchecked
```

## 14. Texts to customers

`bss_list_customer_sms`, `bss_mark_customer_sms_sent`. RatelBSS only writes the queue; the voice VM fetches it.

```mermaid
sequenceDiagram
    participant A as RatelBSS
    participant DB as PostgreSQL
    participant V as Sender (voice VM, every minute)
    participant S as S-CSCF
    participant P as Customer's phone

    A->>DB: queue a text (welcome, call, data or plan), once by its key
    V->>A: GET /v1/pay/customer-sms
    A-->>V: unsent texts of lines in service
    V->>S: is the number registered?
    alt registered
        V->>P: text from 555
        V->>A: POST /v1/pay/customer-sms/{id}/sent
        A->>DB: sent_at
    else
        Note over V: try again next minute
    end
```

## 15. Suspend, reinstate and terminate

`bss_suspend_line`, `bss_reinstate_line`, `bss_terminate_line`

```mermaid
sequenceDiagram
    actor S as Staff
    participant A as RatelBSS
    participant DB as PostgreSQL
    participant L as RatelLink

    S->>A: suspend, reinstate or terminate (reason, Idempotency-Key)
    Note over A: Terminate needs an admin
    A->>DB: lock the line
    alt the state machine refuses the move
        A-->>S: 409
    else suspend or terminate
        A->>L: deactivate
        L->>L: remove the subscriber, release the address (held 24 hours)
        A->>DB: state, audit, and on terminate the SIM is retired
        A-->>S: done
    else reinstate
        A->>L: activate, then slow speeds if it was out of data on such a plan
        A->>DB: back to the state before, audit
        A-->>S: done
    end
    Note over A,L: RatelLink fails: 502 and the line keeps its state
```

## 16. The Network page

`network_post_report`, `bss_get_network`
([ADR 0014](../adr/0014-rateldesk-roles-and-a-read-only-network-page.md))

```mermaid
sequenceDiagram
    participant W as netwatch (three VMs)
    participant A as RatelBSS
    participant DB as PostgreSQL
    actor N as NOC or admin

    loop every 30 seconds
        W->>W: services, eNodeBs, counts, disk
        W->>A: POST /v1/network/reports (the VM's own key)
        A->>DB: replace this VM's report
        Note over A: voice: did registered phones drop by half or more?
    end
    N->>A: GET /v1/network
    A->>DB: the latest reports
    A-->>N: up, down, or stale after 90 seconds without a report
```
