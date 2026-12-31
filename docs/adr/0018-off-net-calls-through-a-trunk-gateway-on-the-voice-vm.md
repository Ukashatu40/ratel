# ADR 0018: off-net calls go through a trunk gateway on the voice VM, straight to the carrier

- **Status:** Accepted (project lead, 2026-12-05)
- **Date:** 2026-12-05
- **Deciders:** the project lead
- **Related:** [network/voice/interconnect](../../network/voice/interconnect/README.md) (how it works, install, rollback), [ADR 0013](0013-prepaid-calls-and-sms-authorised-by-bss-app.md) (prepaid calls)

## Context

Our lines could only call each other. Calls to and from other networks need an interconnect.

The plan of October was to go through the VOS3000 softswitch that carries Ratel Phone traffic. Since
then two things changed. The voice VM moved to the datacenter and took the public address that
the network's earlier core used, and the interconnect carriers already trust that address for a SIP
trunk. And VOS3000 is a weak place to add traffic: it runs on an operating system past its end of
life, its main process crashed 30 times in two and a half days in October, and changes to it go
through another department.

Tested from the voice VM on 2026-12-05, with nothing built yet (raw SIP, no IMS):

- the first carrier answers our address, and a test call reached a mobile phone and rang it once
  the numbers were in `+234` form and the caller was in `P-Asserted-Identity`. Without the plus:
  `403`. Without `P-Asserted-Identity`: `480`. It offers and answers G.711 A-law with
  telephone-event, with early media;
- the second carrier answers but has no route for our address (`503 No Treatment Reached`).

The phones speak AMR-WB and AMR, and the carrier G.711. The stack's rtpengine decodes AMR but cannot
encode it (`rtpengine --codecs`: "supported for decoding only"), because Debian's standard
`libavcodec59` leaves the AMR encoders out. With Debian's `libavcodec-extra59` the same rtpengine
reports AMR and AMR-WB "fully supported" (tested on the voice VM, in a throwaway container).

## Decision

1. **Direct trunk.** The IMS talks to the carrier itself, from the voice VM's public address. VOS3000
   is not in the path of LTE voice.
2. **A trunk gateway, separate from the IMS containers.** Two new containers on the voice VM, both
   on the host's network so they own the public address:
   - `trunk`: a small Kamailio proxy (the stack's own image). It is the only thing the carrier
     talks to, and the only way out. It fixes the number formats, puts the caller in
     `P-Asserted-Identity`, removes IMS-only headers, refuses texts, and answers nobody but the
     carrier on the public side and the S-CSCF and I-CSCF on the IMS side.
   - `rtpengine_trunk`: the stack's rtpengine image plus `libavcodec-extra59`, with one interface
     toward the IMS and one toward the carrier. It converts AMR-WB or AMR to G.711 A-law and back,
     on off-net calls only.
   The phones' P-CSCF, S-CSCF, I-CSCF and rtpengine are unchanged apart from two lines in the
   S-CSCF: a gateway entry, and a rule that sends calls to Nigerian numbers outside our IMS block
   to it.
3. **Money is protected before launch.** Call charging is not live yet (`CALL_CHARGING_FROM`), so an
   off-net call would cost Ratelplus and charge nobody. Until it is, only the numbers listed in
   `OFFNET_ALLOWED_CALLERS` may call out. At any time only Nigerian numbers (`+234` and ten digits)
   may be called: no international destinations, no short codes. Opening it to every line is one
   setting, after call charging is on and the off-net rates are set. Prepaid limits and charging
   then work as for any call (ADR 0013): bss-app already rates a number outside our ranges as
   off-net.
4. **Inbound.** Calls from the carrier to our IMS block go to the I-CSCF as `tel:<msisdn>`, with the
   caller shown as `+234...`. Anything else from the carrier gets `404`; anything from another
   address gets no answer, and the firewall drops it first.
5. **No addresses in the repository.** The carrier's addresses and ours come from the voice VM's
   `.env`.

## Alternatives considered

| Option | Why not |
| ------ | ------- |
| Through VOS3000 (the October plan) | Old, unstable, run by another department, and it cannot convert AMR either ("audiotranscode not registered"). The direct trunk already works. |
| Convert audio in the phones' own rtpengine | Every call, on-net too, would depend on the change, and the P-CSCF would have to know which calls are off-net. A second rtpengine keeps the risk on off-net calls. |
| A FreeSWITCH or Asterisk media gateway | Another product to run and patch, for what rtpengine already does once its encoders are present. |
| Ask phones and carrier to agree on G.711 | VoLTE phones offer AMR-WB and AMR; most never offer G.711. |
| Docker port publishing instead of host networking | The audio ports would be rewritten by NAT, and the addresses in the SDP would not match where the packets come from. |

## Consequences

- Off-net calling works for the listed test lines after phase A (dialled as `+234...`), and for
  national dialling after phase B, which needs one S-CSCF restart.
- Proven before the voice VM is touched: `network/voice/interconnect/test_trunk_route.py` runs the
  real config in a real Kamailio with a real rtpengine and checks 36 things, from the `+234` and
  `P-Asserted-Identity` rules to the codecs on each side and the refusals.
- New on the voice VM: two containers, one firewall table (`inet ratel_trunk`) with its boot unit,
  five settings in `.env`, one dispatcher line and one S-CSCF rule. Each can be rolled back on its
  own; none changes calls between our lines.
- **Found on the first real calls (2026-12-05), and fixed:** the S-CSCF rule must run before the
  stock ENUM-based PSTN route (the IMS DNS answers every number) and must turn the phones' `tel:`
  URIs into `sip:` URIs; and the trunk must hide the IMS topology from the carrier (`topos`), or
  the INVITE is larger than one packet and the carrier never answers the fragments. Details in the
  interconnect README.
- **Toll fraud** is the main new risk. Covered by: the carrier side answers the carrier's
  addresses only, the IMS side answers the S-CSCF and I-CSCF only, the caller must be one of our
  numbers and on the allowlist, and destinations are limited to Nigeria. Prepaid limits apply once
  charging is live. Once it is, a SIM with no line in RatelBSS (a test SIM put straight into the
  HSS) is refused off-net by bss-app (`off_net_not_billed`), unless it is named in
  `OFFNET_UNBILLED_CALLERS`, so opening the trunk to every number in our block cannot let such a
  SIM call other networks unpaid (added 2026-12-09).
- **AMR licensing.** AMR-NB is old and its patents are mostly expired; AMR-WB is managed by a patent
  pool. To be checked before launch; not a blocker for testing.
- **Records.** Off-net calls are interconnect traffic for the NCC CDR REC directive, whose
  Schedule A is still missing. The S-CSCF's call records already include them.
- Later: the second carrier, once it sets up our address; the carrier's media addresses in the
  firewall once seen on a real call; SDP preconditions if a phone requires them; calls to Ratel
  Phone numbers on VOS3000 (to be tested through the carrier).

## Sources

- [rtpengine documentation: transcoding](https://rtpengine.readthedocs.io/en/latest/transcoding.html)
- [FFmpeg: AMR-WB encoding via libvo-amrwbenc](https://lists.ffmpeg.org/pipermail/ffmpeg-cvslog/2011-April/036230.html)
