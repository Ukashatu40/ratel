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
   through. Go to "Where is the fault?".
3. **"Too few to say".** Normal at night. Make a test call if you are unsure.

"Reached the other phone" includes declined and unanswered calls: the network did its job.

## Where is the fault?

| What you see | Look at first |
| ------------ | ------------- |
| Only **To another network** or **From another network** fails | The carrier trunk and the gateway on the voice VM |
| Only **Ratelplus to Ratelplus** fails | The IMS containers, and **VoLTE registered** on the Network tab |
| Every type fails | The voice VM and the core: the Network tab names what is down |
| One number fails, others work | That phone or line: is it on, registered and active? |

## Results and codes

The code is the network's own (SIP). Seen in the lab unless marked.

| Result | Code | Meaning |
| ------ | ---- | ------- |
| Answered | 200 | It connected |
| Caller hung up before it was answered | 487 | Also a long ring that nobody answered |
| Declined | 603 | The other person refused it. Some phones send 486 instead |
| Not answered | 486; 600 (not seen yet) | Busy, declined or no reply. They look the same |
| Could not be reached | 408; 480, 404 (not seen yet) | The phone is off or out of coverage. A few are normal |
| Could not be reached | 500 alone | Not the usual pattern for a phone that is off, which gives 408 too. Suspect our side: check the HSS |
| Failed | any other, such as 503 | Suspect the network or the carrier |
| any | Not recorded | A call from before the code was kept |

### Calls to another network

Seen on the live network, 28 to 30 December 2026:

- **500 alone** was usually the carrier refusing the call. The carrier answers 503 and our gateway
  passes it back as 500. It also appeared when a customer dialled a number one digit short: the
  call server took it for one of our own numbers and the HSS did not know it.
- **Many 408 together** meant the carrier's answers were not reaching us at all. The caller waits
  about ten seconds and the call fails, while the called phone may still ring.

The gateway's log tells the two apart. On the voice VM:
`docker logs trunk 2>&1 | grep "trunk: ended"`. See `network/voice/interconnect/README.md`.

### Calls to our own numbers

- **480** from our own call server means the number is ours and no phone is registered for it:
  the phone is off, or VoLTE is not set up on it. A caller on another network hears their own
  network's "switched off" message. See `network/voice/scscf-absent/README.md`.
- Until 31 December 2026 the same call ended with a general 500 in the first second, and it was
  not on this page at all.

## What the page cannot show

- Calls refused before the call server: no airtime, or the caller's phone not registered.
- Calls in progress (the Network tab has the count) and sound quality.
- An answered call whose hang-up was never recorded. It is dropped after six hours.

So "no failures" is not proof that everyone can call. If customers complain and this page is quiet,
check **VoLTE registered**.
