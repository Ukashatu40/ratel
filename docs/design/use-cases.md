# Use cases

Who uses the platform and what for. Product rules are in [PRODUCT_RULES.md](../PRODUCT_RULES.md); this page
shows how they come together.

## Actors

| Actor | Who | Reaches the platform through |
| ----- | --- | ---------------------------- |
| Customer | Owns a line | The phone, texts to 555, the RatelPay page |
| Agent | Customer care (role `agent`) | RatelDesk |
| Admin | Role `admin` | RatelDesk |
| NOC | Network operations (role `noc`) | RatelDesk, Network page |
| Auditor | Role `auditor`, reads only | RatelDesk |
| Operator | Runs the servers | Command line tools on the VMs, [runbooks](../runbooks/) |
| Paystack, BIA | Payment and identity providers | HTTPS |
| Voice VM | IMS, 555 service, SMS centre | API with its own key |
| Timers | Scheduled jobs | [lld.md](lld.md#scheduled-jobs) |

## Diagrams

### Customer

```mermaid
flowchart LR
    C(["Customer"])
    subgraph sys["Ratelplus"]
        U1(["UC-1 Browse the internet"])
        U2(["UC-2 Call and text"])
        U3(["UC-3 Load a recharge card"])
        U4(["UC-4 Buy airtime by card payment"])
        U5(["UC-5 Buy a bundle"])
        U6(["UC-6 Check the balance"])
        U7(["UC-7 Be told about use and expiry"])
    end
    V["Voice VM"]
    P["Paystack"]
    C --- U1
    C --- U2
    C --- U3
    C --- U4
    C --- U5
    C --- U6
    U7 --- C
    U2 --- V
    U4 --- P
    U7 --- V
```

### Staff

```mermaid
flowchart LR
    AG(["Agent"])
    AD(["Admin"])
    AU(["Auditor"])
    NO(["NOC"])
    BI["BIA"]
    subgraph sys["RatelDesk"]
        U8(["UC-8 Sign in"])
        U9(["UC-9 Register a customer"])
        U10(["UC-10 Check a NIN"])
        U11(["UC-11 Decide KYC"])
        U12(["UC-12 Sell and activate a line"])
        U13(["UC-13 Sell a plan or bundle"])
        U14(["UC-14 Find and read a line"])
        U15(["UC-15 Suspend or reinstate"])
        U16(["UC-16 Terminate a line"])
        U17(["UC-17 Manage plans and rates"])
        U18(["UC-18 Manage vouchers"])
        U19(["UC-19 Put SIMs and numbers in stock"])
        U20(["UC-20 Read money and reports"])
        U21(["UC-21 NCC monthly KYC file"])
        U22(["UC-22 Watch the network"])
    end
    AG --- U9
    AG --- U10
    AG --- U12
    AG --- U13
    AG --- U15
    AG --- U14
    AG --- U20
    AD -->|"all an agent does"| AG
    AD --- U11
    AD --- U16
    AD --- U17
    AD --- U18
    AD --- U19
    AD --- U21
    AD --- U22
    AU --- U14
    AU --- U20
    NO --- U14
    NO --- U22
    U10 --- BI
    U12 -.->|includes| U13
```

Everyone signs in first (UC-8).

### The system by itself

```mermaid
flowchart LR
    T["Timers and agents"]
    V["Voice VM"]
    subgraph sys["Ratelplus"]
        U23(["UC-23 Meter usage and calls"])
        U24(["UC-24 Rate usage, charge calls"])
        U25(["UC-25 Stop and restore data"])
        U26(["UC-26 Authorise a call or a text"])
        U27(["UC-27 Check the ledger"])
        U28(["UC-28 Report the network"])
    end
    T --- U23
    T --- U24
    T --- U25
    T --- U27
    T --- U28
    V --- U26
    U24 -.->|leads to| U25
```

## Roles and permissions

From `PERMISSIONS` in `services/app/bss_lines/domain/staff.py`, checked by a test. Empty means no. Reasons:
[ADR 0014](../adr/0014-rateldesk-roles-and-a-read-only-network-page.md); `export_calls` is the one permission
an admin does not hold ([ADR 0023](../adr/0023-call-records-with-their-carrier-cost-and-an-export.md)).

| Permission | Agent | Admin | NOC | Auditor |
| ---------- | ----- | ----- | --- | ------- |
| `read_customers` | yes | yes | | yes |
| `read_lines` | yes | yes | yes | yes |
| `grant_data` | | yes | | |
| `manage_interconnect` | | yes | | |
| `read_catalogue` | yes | yes | yes | yes |
| `read_stock` | yes | yes | | yes |
| `read_finance` | yes | yes | | yes |
| `create_customer` | yes | yes | | |
| `create_line` | yes | yes | | |
| `sell_offer` | yes | yes | | |
| `activate_line` | yes | yes | | |
| `suspend_line` | yes | yes | | |
| `verify_kyc` | | yes | | |
| `terminate_line` | | yes | | |
| `manage_catalogue` | | yes | | |
| `manage_vouchers` | | yes | | |
| `manage_stock` | | yes | | |
| `view_network` | | yes | yes | |
| `read_calls` | | yes | yes | yes |
| `export_calls` | | | | yes |
| `view_device_location` | | yes | yes | |
| `read_staff` | | yes | | yes |
| `manage_staff` | | yes | | |

`suspend_line` also covers reinstating. Every `manage_staff` change also asks for the admin's own password.
The first admin is made on the server with `staff_cli`
([ADR 0020](../adr/0020-staff-accounts-managed-in-rateldesk.md)).

## Main use cases in full

### UC-3 Load a recharge card

| | |
| - | - |
| Actor | Customer |
| Before | A live line. A card that is on sale |
| Steps | 1. Text `CARD` and the 16-digit PIN to 555, or type the number and PIN on the RatelPay page. 2. The platform finds the card and adds its value to the airtime. 3. The customer sees the amount and the new balance |
| Refused | PIN mistyped: asked to check it, not counted. Any other reason: one general refusal. 5 failures in an hour: wait |
| After | Card used, one `top_up` entry. The same card sent again by the same line says it was already added |
| Flow | [Sequence 10](sequences.md#10-redeem-a-voucher) |

### UC-4 Buy airtime by card payment

| | |
| - | - |
| Actor | Customer, Paystack |
| Before | Payments set up on the server. The amount is within the limits an admin set |
| Steps | 1. Text `BUY` and the amount to 555. 2. Open the Paystack link and pay. 3. Paystack confirms, the platform asks Paystack again and adds the airtime |
| Refused | Amount outside the limits. Different amount or currency paid: marked failed, nothing added |
| After | One `top_up` entry however many times Paystack reports it |
| Note | The card form on the RatelPay page is switched off for now |
| Flow | [Sequence 11](sequences.md#11-pay-with-paystack) |

### UC-9 and UC-10 Register a customer and check the NIN

| | |
| - | - |
| Actor | Agent, BIA |
| Before | The customer is present with their NIN |
| Steps | 1. Enter name, NIN, date of birth, contact, address. 2. Run the NIN check. 3. Name and date of birth match: the customer is verified |
| Refused | Not a NIN, no date of birth, or checked under 10 minutes ago: BIA is not asked |
| Otherwise | No match or BIA not answering: the customer stays pending and an admin decides with the documents (UC-11) |
| After | Every check and decision is in the customer's history. On a match, NIMC's record is kept |
| Flow | [Sequence 2](sequences.md#2-register-a-customer-and-check-the-nin) |

### UC-12 Sell and activate a line

| | |
| - | - |
| Actor | Agent, customer |
| Before | KYC verified for activation. A SIM and a number in stock, the SIM's keys already imported in RatelLink |
| Steps | 1. Choose customer, SIM, number and plan. 2. The customer tops up. 3. Buy the plan from the airtime. 4. Activate. 5. The phone attaches |
| Refused | SIM or number just taken: choose again. Plan retired. KYC not verified. Plan not paid |
| RatelLink fails | Nothing changes in RatelBSS, try again |
| After | Line active, history written, welcome text queued |
| Flow | [Sequence 3](sequences.md#3-sell-a-line-and-activate-it) |

### UC-13 Sell a plan or bundle

| | |
| - | - |
| Actor | Agent. The customer does the same for a bundle (UC-5) |
| Before | The line is not suspended or terminated. Enough airtime |
| Steps | 1. Choose the offer. 2. The price leaves the airtime, VAT shown apart in the ledger. 3. The allowance starts |
| Refused | Not enough airtime: the missing amount is shown |
| After | A line without data gets it back at once, or at the next rating run if RatelLink was not reachable |
| Flow | [Sequence 5](sequences.md#5-buy-a-plan-or-bundle-and-get-data-back) |

### UC-15 and UC-16 Suspend, reinstate, terminate

| | |
| - | - |
| Actor | Agent for suspend and reinstate, admin to terminate |
| Before | A move the line's state allows |
| Steps | 1. Choose the action and a reason. 2. Confirm. 3. RatelLink applies it, then RatelBSS records it |
| After | Suspended: no service until reinstated, back to the state before. Terminated: final, the SIM is retired |
| Flow | [Sequence 15](sequences.md#15-suspend-reinstate-and-terminate) |

### UC-18 Manage vouchers

| | |
| - | - |
| Actor | Admin |
| Steps | 1. Request a batch. 2. Approve. 3. Print: the PDF comes once. 4. Mark in stock, then on sale |
| Refused | A step out of order. Printing twice. Printing without the PIN key on the server |
| Otherwise | Lost or stolen cards: look up by serial and lock the card or the whole batch |
| Flow | [Sequence 9](sequences.md#9-request-approve-and-print-vouchers) |

### UC-26 Authorise a call

| | |
| - | - |
| Actor | Voice VM, for the customer who calls |
| Before | Call charging is on |
| Steps | 1. The voice VM asks before the call goes on. 2. The platform holds the airtime and answers with the longest time. 3. The call ends and the hold shrinks to the cost. 4. The call record is charged |
| Refused | Under 10 seconds of airtime. Line not in service |
| Always allowed | Emergency and free numbers |
| RatelBSS silent | The call is allowed for 2 minutes |
| Flow | [Sequence 12](sequences.md#12-a-prepaid-call) |

## Traceability

| Use case | Operations | Module | Sequence |
| -------- | ---------- | ------ | -------- |
| UC-1 Browse | none, LTE | RatelCore | [4](sequences.md#4-the-phone-attaches) |
| UC-2 Call and text | `bss_authorize_call`, `bss_end_call`, `bss_charge_sms` | `bss_money` | [12](sequences.md#12-a-prepaid-call), [13](sequences.md#13-a-text-from-a-phone) |
| UC-3 Recharge card | `bss_redeem_voucher` | `bss_money` | [10](sequences.md#10-redeem-a-voucher) |
| UC-4 Card payment | `bss_start_payment`, `bss_get_payment`, `bss_paystack_webhook` | `bss_money` | [11](sequences.md#11-pay-with-paystack) |
| UC-5 Buy a bundle | `bss_list_bundles`, `bss_buy_bundle_by_number` | `bss_money` | [5](sequences.md#5-buy-a-plan-or-bundle-and-get-data-back) |
| UC-6 Balance | `bss_get_line_balance_by_number` | `bss_money` | |
| UC-7 Be told | `bss_list_customer_sms`, `bss_mark_customer_sms_sent` | `bss_lines`, `bss_money` | [14](sequences.md#14-texts-to-customers) |
| UC-8 Sign in | `bss_staff_login`, `bss_staff_me`, `bss_staff_logout` | `bss_lines` | [1](sequences.md#1-staff-sign-in) |
| UC-9 Register | `bss_create_customer` | `bss_lines` | [2](sequences.md#2-register-a-customer-and-check-the-nin) |
| UC-10 NIN check | `bss_check_nin` | `bss_lines` | [2](sequences.md#2-register-a-customer-and-check-the-nin) |
| UC-11 Decide KYC | `bss_decide_kyc`, `bss_get_customer_history` | `bss_lines` | [2](sequences.md#2-register-a-customer-and-check-the-nin) |
| UC-12 Sell and activate | `bss_create_line`, `bss_activate_line`, `link_activate_line` | `bss_lines`, `ratel_link` | [3](sequences.md#3-sell-a-line-and-activate-it) |
| UC-13 Sell an offer | `bss_buy_offer` | `bss_money` | [5](sequences.md#5-buy-a-plan-or-bundle-and-get-data-back) |
| UC-14 Read a line | `bss_list_lines`, `bss_get_line`, `bss_get_line_usage`, `bss_get_line_calls`, `bss_get_line_network` | `bss_lines`, `bss_money` | |
| UC-15 Suspend, reinstate | `bss_suspend_line`, `bss_reinstate_line` | `bss_lines`, `ratel_link` | [15](sequences.md#15-suspend-reinstate-and-terminate) |
| UC-16 Terminate | `bss_terminate_line` | `bss_lines`, `ratel_link` | [15](sequences.md#15-suspend-reinstate-and-terminate) |
| UC-17 Plans and rates | `desk_get_catalogue`, `desk_create_offer`, `desk_retire_offer`, `desk_update_catalogue_settings` | `bss_money` | |
| UC-18 Vouchers | `desk_request_voucher_batch`, `desk_advance_voucher_batch`, `desk_print_voucher_batch`, `desk_lock_voucher_batch`, `desk_lock_voucher` | `bss_money` | [9](sequences.md#9-request-approve-and-print-vouchers) |
| UC-19 Stock | `desk_import_sims`, `desk_import_numbers` | `bss_lines` | |
| UC-20 Money, reports | `bss_dashboard`, `bss_wallet_summary`, `bss_list_ledger`, `bss_get_line_receipts` | `bss_money` | |
| UC-21 NCC file | `bss_ncc_kyc_report` | `bss_lines` | |
| UC-22 Network | `bss_get_network`, `bss_get_network_calls_summary`, `bss_list_network_calls`, `bss_get_live_calls`, `bss_list_call_records`, `bss_get_call_records_summary`, `bss_export_call_records` | `network_watch`, `bss_money` | [16](sequences.md#16-the-network-page) |
| UC-23 Meter | `link_list_assignments`, `meter_ingest_usage`, `meter_ingest_calls`, `meter_replace_live_calls` | `meter_agent`, `meter_api` | [6](sequences.md#6-metering-data) |
| UC-24 Rate and charge | none, jobs | `bss_money` | [7](sequences.md#7-rating), [12](sequences.md#12-a-prepaid-call) |
| UC-25 Stop and restore data | `meter_get_data_blocks`, `link_set_data_mode` | `bss_lines`, `meter_agent`, `ratel_link` | [7](sequences.md#7-rating), [8](sequences.md#8-data-gate) |
| UC-26 Authorise | `bss_authorize_call`, `bss_charge_sms` | `bss_money` | [12](sequences.md#12-a-prepaid-call), [13](sequences.md#13-a-text-from-a-phone) |
| UC-27 Ledger check | none, job | `bss_money` | |
| UC-28 Network report | `network_post_report` | `netwatch`, `network_watch` | [16](sequences.md#16-the-network-page) |
