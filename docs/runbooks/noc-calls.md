# Are calls going through? A guide for the NOC

Open RatelDesk, **Network**, then **Calls**. The page only shows; fixes are made on the terminal. It
refreshes every 15 seconds, and a call appears a minute or two after it ends. Why the NOC sees this:
[ADR 0021](../adr/0021-the-noc-sees-every-call.md).

These are customers' private calls. Look up a number only for a fault or a complaint, and never copy
the list into a chat.

## Read it in this order

1. **Yellow, "These figures may be out of date".** Fix this first: the page cannot be trusted. Check
   the voice VM, then `ratel-meter-calls` ([deploy/voice](../../deploy/voice/README.md)). Calls made
   meanwhile are not lost; they arrive when the service is back.
2. **Red, "Calls are failing".** In the last 30 minutes at least half of 10 or more calls did not get
   through, wrong numbers left out. Go to "Where is the fault?".
3. **"Too few to say".** Normal at night. Make a test call if you are unsure.

"Reached the other phone" includes declined and unanswered calls: the network did its job.

## Where is the fault?

| What you see | Look at first |
| ------------ | ------------- |
| Only calls to or from **one network** fail, such as MTN | The route to that network, which is the carrier's: give the network lead the name, the times and the codes |
| Calls to or from **every other network** fail | The carrier trunk and the gateway on the voice VM |
| Only **Ratelplus to Ratelplus** fails | The IMS containers, and **VoLTE registered** on the Network tab |
| Every type fails | The voice VM and the core: the Network tab names what is down |
| One number fails, others work | That phone or line: is it on, registered and active? |

### By network: what the names mean

**By network** counts the calls to and from each network, and how many did not get through each way. A few calls say
little: compare networks over 24 hours or 7 days.

- The name is the network **the number was first given to**, read from its first digits in the NCC's numbering plan. An
  owner can move a number to another network and keep it, and nothing we receive says so. So one call "To MTN" may have
  gone to a phone that is on Airtel now. Across many calls the picture holds.
- **Landline** is any number with an area code. **Other Nigerian network** is one of the small ones in the plan.
  **Unknown network** is a number the plan does not have, usually hidden by the caller. Many of them at once are worth a
  report: a carrier may be sending numbers in a new form.
- The **network** is not the **carrier**. The network is whose number it is; the carrier is who we hand the call to.
- Never use the name to price a call or to check a carrier's invoice.

### Wrong number dialled

One of our customers dialled a number that cannot be right, and the call failed inside our network. It is nobody's fault
but the number's, so it belongs to no network and never counts towards "Calls are failing". It does count in **Did not get
through** and in the codes, usually as 500 or 408.

| The page says | Example | What to tell the customer |
| ------------- | ------- | ------------------------- |
| No 0 in front | `803 123 4567` | Dial the 0 first: `0803...` |
| Too few digits | `0803 123 456`, or one of our own numbers a digit short | A Nigerian number has 11 digits with the 0, or `+234` and 10 |
| Too many digits | `0803 123 45678`, or `+234 0803...` with the 0 kept | The same; after `+234` the 0 is left out |

An answered call, or one that was offered to a carrier, is never marked so. A call to a right number that nobody has, or
to a number abroad, is not marked either. **Many at once from different customers** is worth a report to the network
lead: a phone or a setting may be changing what people dial.

**When the NCC changes its plan:** the prefixes are in `services/app/bss_money/domain/networks.py`, from
<https://ncc.gov.ng/node/498>. Change the table, its date and the rows in `tests/app/bss_money/domain/test_networks.py`, and
deploy `app`. Old calls take the corrected name too, as names are not stored.

## Results and codes

The code is the network's own (SIP). Seen in the lab unless marked.

| Result | Code | Meaning |
| ------ | ---- | ------- |
| Answered | 200 | It connected |
| Caller hung up before it was answered | 487 | Also a long ring that nobody answered |
| Declined | 603 | The other person refused it. Some phones send 486 instead |
| Not answered | 486; 600 (not seen yet) | Busy, declined or no reply. They look the same |
| Could not be reached | 408; 404 (not seen yet) | The phone is off or out of coverage. A few are normal |
| Could not be reached | 480 | On a call to another network, the carrier's answer, for one of several reasons: see "The reason behind a 480 or a 500". On a call to our own number, the phone is off or not registered |
| Could not be reached | 500 alone | Not the usual pattern for a phone that is off, which gives 408 too. Suspect our side: check the HSS |
| Failed | any other, such as 503 | Suspect the network or the carrier |
| any | Not recorded | A call from before the code was kept |

### Calls to another network

Seen on the live network, 28 to 30 December 2026:

- **500 alone** was usually the carrier refusing the call. The carrier answers 503 and our gateway
  passes it back as 500. It also appears when a customer dials a wrong number: the call server
  takes it for one of our own and the HSS does not know it. The page marks those calls.
- **Many 408 together** meant the carrier's answers were not reaching us at all. The caller waits
  about ten seconds and the call fails, while the called phone may still ring.

The gateway's log tells the two apart: see the next section.

### The reason behind a 480 or a 500

The page shows only the code. The gateway's log also has the reason the other side gave. On the voice VM, for the last
24 hours, as counts with no numbers:

```bash
docker logs --since 24h trunk 2>&1 | grep "trunk: ended" | grep -oE "far side answered.*|no reply at all.*|no final answer.*" | sort | uniq -c | sort -rn
```

For one customer, with the last four digits of **our** number in place of `1234` (times are UTC, WAT is one hour later):

```bash
docker logs -t --since 24h trunk 2>&1 | grep "trunk: ended" | grep -F "...1234:"
```

Seen on the live network on 31 December 2026 and 1 January 2027, unless marked:

| The log says | The page shows | Meaning | What to do |
| ------------ | -------------- | ------- | ---------- |
| `486`, `cause=17` | 486 | Busy | Nothing |
| `480`, `cause=19` | 480 | It rang and nobody answered. The page still says "Could not be reached" | Nothing |
| `480`, `cause=20`; `cause=18` (not seen yet) | 480 | The phone is off or does not respond | Nothing |
| `480`, `cause=16` | 480 | Ended normally, no fault named | Nothing, unless one number keeps getting it |
| `480`, `cause=31` | 480 | The carrier gave no real reason | If other calls work, try the number from another network. If it is reachable there, or many numbers get this, tell the network lead |
| `503`, `No Treatment Reached` | 500 | The carrier has no route set up for the call | Tell the network lead, who asks the carrier |
| `503`, `Max. egress session rate limit reached` | 500 | A limit was reached on the carrier's side | Tell the network lead, at once if there are many |
| `500`, `cause=38` | 500 | The other network says it is out of order | Try again later; tell the network lead if it goes on |
| `500`, `HSS responded with unknown...` | 500 | A call **to** us for one of our numbers that the HSS does not know | Check the number and its line in RatelDesk |
| `no reply at all from the far side` | 408 | The carrier did not answer us | One is nothing. Many: tell the network lead at once |

When you report a fault, give the time in UTC, the reason, and the last four digits only. The carrier needs the full
numbers: the network lead sends those to them directly, never in a group chat.

### Calls to our own numbers

- **480** from our own call server means the number is ours and no phone is registered for it:
  the phone is off, or VoLTE is not set up on it. A caller on another network hears their own
  network's "switched off" message. See `network/voice/scscf-absent/README.md`.
- Until 31 December 2026 the same call ended with a general 500 in the first second, and it was
  not on this page at all.

## Live calls: how many at once?

The **Live calls** tab shows the calls going on now, with both numbers, and the most at once in the last
hour, 24 hours or 7 days ([ADR 0022](../adr/0022-calls-going-on-now.md)).

- The voice VM sends the list every minute, so a call shows up to about a minute after it is answered and
  leaves up to about a minute after it ends. A very short call may only show under **Calls**.
- **"Not known"** means the voice VM is silent, not that nobody is talking. Check `ratel-meter-calls`.
- **To** and **From other networks** together are the calls on the carrier trunk. If their most at once
  stops at the same number every busy hour while calls to other networks fail, the trunk may be full: ask the
  carrier how many calls at once it allows.
- **"May be over"** marks a call longer than 2 hours: its hang-up may never have been recorded. Such a call still counts in
  **Calls now** and goes after six hours. Several at once: tell the network lead
  ([why it happens](../../network/voice/scscf-hangup/README.md)).
- If the number falls to zero in the middle of the day, make a test call at once.

## Which carrier? The Call records page

The Calls tab says whether calls get through now. **Call records** in the menu says through which carrier, and for
how long back ([ADR 0023](../adr/0023-call-records-with-their-carrier-cost-and-an-export.md)):

- **Carriers compared** puts each carrier's calls, answered share, talk time and most frequent failure side by side for
  the days chosen. The failure shown is what the carrier itself answered: a carrier's 503 reaches our call server as
  500, and this page shows the 503.
- Choose a carrier to see only its calls. A call offered to more than one carrier lists them in the order tried.
- **No carrier** is a call between two of our own numbers, a misdialled number that never left our network, or a call
  received before 31 December 2026.
- **Network** is whose number the other side has, such as MTN: see "By network" above for what it can and cannot say.
- **Rated** is what the call costs under the tariff, not money taken. **Charged** stays empty while call charging is
  off.
- Only an auditor sees **Export CSV**. It takes the days on the page or one day chosen in the dialog, with the page's
  filters, and asks for a reason that goes into the audit log.

## What the page cannot show

- Calls refused before the call server: no airtime, or the caller's phone not registered.
- Phones that are still ringing, and sound quality.
- An answered call whose hang-up was never recorded. It is dropped after six hours.

So "no failures" is not proof that everyone can call. If customers complain and this page is quiet,
check **VoLTE registered**.
