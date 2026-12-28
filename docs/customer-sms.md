# SMS to customers: welcome, call summaries, data warnings, top-ups and purchases

The app sends customer notifications from short number 555.

| Kind | When | Text |
| ---- | ---- | ---- |
| `welcome` | once per line, after its activation in RatelDesk | `Welcome to Ratelplus! Your number is 0XXXXXXXXXX. Text MENU to 555 for balance, bundles and top-up.` |
| `call` | after each call that cost something | `Last call to 08031234567: 2m 15s, cost N22.50. Balance N477.50. Text MENU to 555.` |
| `data_low` | a fifth or less of the line's current data left | `Ratelplus: you have 1.0GB of data left. Text MENU to 555 to buy more before it runs out.` |
| `data_finished` | the line ran out of data | `Ratelplus: your data is finished. Calls and texts still work. Text MENU to 555 to buy a bundle.` (on a plan that slows: browsing is now slow) |
| `plan_ending` | the plan ends within a day and no renewal is waiting | `Ratelplus: your plan ends on 13 Dec at 18:00. Text MENU to 555 to renew and keep browsing.` |
| `plan_ended` | the line expired (only within a day of the end) | `Ratelplus: your plan has ended. Calls and texts still work. Text MENU to 555 to renew and browse again.` |
| `renew_ending` | last 24 hours of usable data | Ratel Plus ends 13 Dec at 18:00 WAT. Auto-renewal takes N3,500 from airtime then or if data ends sooner. Text STOP to 555 to cancel. |
| `renew_low` | at or below 20% of usable data | 20% or less data left. Ratel Week auto-renews for N700 from airtime when data runs out or expires. Text STOP to 555 to cancel. |
| `renew_short` | data has ended and the balance cannot cover renewal | Insufficient airtime to auto-renew Ratel Week for N700. No charge. We will retry after top-up. Text STOP to 555 to cancel. |
| `top_up` | money added to the wallet: a voucher, a payment through RatelPay, a manual credit (`ops_cli wallet credit`) | `N25,000 added to your Ratelplus line. Balance N25,000. Text MENU to 555.` |
| `purchase` | a plan or a bundle bought: RatelDesk, 555, RatelPay or the automatic renewal | `Ratel Max 30 is active: 1TB until 18 Jan. Balance N0. Text MENU to 555.` |

Every five minutes the rating job checks the remaining data and end date. It queues each
renewal alert once per consent version and allowance or end date. The two advance notices can
both apply and include a low airtime hint if needed. A one-day plan can enter the 24-hour window
on the first pass. Times are West Africa Time. Fast usage between runs can skip the low threshold.

Only opted-in lines on the agreed price of a plan still on sale get renewal messages, and only
when automatic charging is enabled. These replace ordinary data reminders. A future allowance
suppresses renewal warnings. Money held for an active call alone does not prompt a top-up.
The SMS list rechecks renewal notices on every poll so a line returning after STOP, a plan
change, renewal or top-up gets only applicable alerts. The sender needs IMS registration.
Delivery is not guaranteed before charging. No warning changes when the billing job renews.

The top-up and purchase SMS were added on 2026-12-19 (project lead), because a customer who
topped up or bought a bundle was told nothing (`bss_money/domain/money_sms.py`). Money is shown in
whole naira when it is whole (N25,000, not N25,000.00). An offer name the SMS cannot carry (other
characters than plain ASCII, or too long for one SMS) is replaced by "Your plan" or "Your bundle",
so a name can never make a purchase fail.

When the wallet could not cover the whole call, the summary says so and how to top up:
`Last call to 08031234567: 2m 15s, cost N22.50, N7.50 unpaid. Balance N0.00. Text BUY 500 to 555 to top up.`

Every text fits one SMS of plain characters (160, ASCII). Naira is written N: the naira sign is not
in the GSM 7-bit alphabet and would make phones count 70 characters per SMS. A "service message"
(a pop-up that is not stored, network USSD or class 0 flash SMS) is not used: the iPhone and the
desk phone do not support USSD over IMS, the SMS centre does not set class 0, and iPhones mostly
do not show it.

## How it works

1. What an SMS reports queues it, in the same transaction, in `customer_sms`:
   - activation (bss_lines, `services/activation.py`): the welcome, key `welcome:<line>`;
   - call charging (bss_money, `services/call_charging.py`): the summary, key `call:<call record>`,
     with the balance after the charge.
   - a top-up (bss_money, `services/vouchers.py`, `services/payments.py`, `ops_cli.py`): key
     `top_up:<ledger entry>`, with the balance after the credit;
   - a Super Admin complimentary bundle queues a notice with its volume, expiry in WAT and
     zero airtime charge. This uses the existing bundle notification type and a separate
     `complimentary:<bucket>` key. Retries never enqueue a second notice.
   - a purchase (bss_money, `services/purchase.py`): key `purchase:<bucket>`, with the offer's data,
     its end date and the balance after the purchase.
   The key is unique, so a replayed activation or a call handled twice queues nothing more. An SMS
   problem can never fail what it reports. The text is final when queued.
2. The voice VM asks bss-app what is due (`GET /v1/pay/customer-sms`): unsent SMS of lines in
   service (active, out of data, expired), oldest first.
3. It sends one only once the number is registered on the IMS, because the SMS centre gives up on
   a phone it cannot reach after about a minute (6 retries). Sent from 555, through the same SMS
   centre entry point as the 555 answers.
4. It then marks it sent (`POST /v1/pay/customer-sms/{sms_id}/sent`). A repeat changes nothing.

RatelBSS does not talk to the network: the voice VM pulls the queue, as it does for 555 and USSD.
Both paths are voice VM only, through the reverse proxy, which adds the payments key
(`deploy/bss-app/nginx`, `add-selfcare-paths.py`).

Phones show 555 as it is, not as +555: the SMS centre sends a short number with the address type
"unknown" (0x81) instead of "international" (0x91), which made 647 show as +64 7
(network/voice/ussd, `apply-smsc-shortcode.py`).

## Timing

Calls are charged by their own job every minute (`calls_cli`, `ratel-calls.timer`), and the voice
VM checks the queue every minute, so a call summary arrives one to two minutes after the call. Not
during or right at the end of the call: that needs online charging in the IMS core, not built.
No call summary is sent while call charging is off (`CALL_CHARGING_FROM` unset).

## Rules

- One welcome per line, ever. Lines activated before this was deployed get none (no backfill).
- One top-up SMS per credit and one purchase SMS per plan or bundle bought. A replayed credit or
  purchase (the same reference) queues nothing more.
- One summary per charged call. Calls that cost nothing (unanswered, before charging started, from
  another network) get none.
- A line not in service (suspended, terminated) is not sent anything while it is not.
- Marked sent means handed to the SMS centre while the number was registered. Delivery to the phone
  is not reported back by this SMS centre.
- These SMS cost the customer nothing. Texts customers send themselves are charged from airtime
  (2 naira to another Ratelplus line, free to 555, not sent to other networks): docs/catalogue.md,
  ADR 0013.
