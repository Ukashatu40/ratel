# English voice announcements

This module runs on an isolated originating call path. It is disabled by default. The production compose file, IMS routes, SMS, policy and charging configuration are unchanged. Only the second-server fixture defines `RATEL_ANNOUNCEMENTS`.

## Call handling

The original destination must have failed before a pre-answer prompt is eligible. The caller receives SIP 183 with send-only audio followed by a failure. The media endpoint never sends a 200 to an INVITE. A 200 to a CANCEL acknowledges only that cancellation. This is [SIP early media](https://www.rfc-editor.org/rfc/rfc3960.html#section-1). The announcements need an eligible octet-aligned AMR or AMR-WB offer. Unsupported offers keep the failure result.

| Evidence | English message |
| --- | --- |
| 480 with Q.850 cause 20 | Number unreachable |
| 486 or 600 with cause 17 | Line busy |
| 404 or 484 with cause 1 or 28 | Invalid number |
| 480, 408 or 486 with cause 19 | No answer |
| Ambiguous 404, 408, 480, 484, 486, 500, 502, 503 or 504 | Call cannot be completed |
| Explicit local prepaid denial for insufficient balance | Please recharge |
| Explicit paid limit on an answered call | One minute remaining, caller only |

The first four use downstream failure evidence based on [RFC 3398](https://www.rfc-editor.org/rfc/rfc3398.html#section-7.2.4.1). No subscriber header selects a file. An ambiguous failure such as a 480 without a usable cause must not claim that a phone was switched off. Q.850 handling currently accepts a single leading Q.850 reason with cause first. A different header layout may produce generic feedback. Kamailio's default [503 mapping](https://www.kamailio.org/docs/modules/5.8.x/modules/tm.html#tm.p.remap_503_500) may expose 500 upstream. The fixture compares both paths with this default intact.

The [English recordings](../../voice-prompts/en/transcripts.json) use a synthetic English voice. The prompts are levelled, split and trimmed from one Sound recording. The same clean reading of “Please try again later” is reused. Each WAV is 16 kHz mono PCM16. There is no external speech service on the call path.

## Components and boundaries

- `announcements.cfg` provides Kamailio hooks. Arm the initial eligible originating INVITE once. Observe provisional replies before changing SDP. Run the failure hook only after all ordinary destinations have failed. Never take ownership of the existing prepaid teardown, media cleanup or carrier retry logic. The fixture uses its own originating proxy and the repository trunk unchanged.
- Prior provisional SDP suppresses local playback, even if the carrier sent silence. Cancellation, emergency and short numbers, a successful answer, in-dialog traffic, decline, required 100rel or preconditions and non-INVITE traffic are excluded. When the local service is absent the short branch timer restores the failure code. Playback duration is bounded by the branch timer.
- `server.py` accepts SIP only from a pinned loopback proxy. A single configured IMS media anchor is allowed. The trial binds only to loopback and runs unprivileged. A random private call identity is used on a separate announcement RTPengine. The endpoint caches retransmission results, caps simultaneous sessions, stops on CANCEL and deletes only its own session. `media.py` plays allowlisted files on the relay. Both containers see the same read-only file names.
- Neither airtime feature has a live payment connection. `ANN_AIRTIME` needs a trusted local denial, an explicit charging flag and the exact reason `insufficient_balance`. Remote 402s do not qualify. The separate, default-off `MinuteWarnings` adapter accepts a paid allocation from a trusted answer event. Unlimited calls and safety timeouts cannot trigger it. Call `end` at release or re-rating. The trial supplies synthetic events only. The adapter has no API to debit or activate charging.

## Reproduce the second-server trial

Use a private, operator-owned temporary directory on the approved second voice VM. Stage the five previously verified Debian packages listed in `qa/codec-sources.txt` under `lib/` there. Their digests are pinned in `qa/codecs.sha256`. No package installation or external pulls are involved. Copy this directory into its own trial subdirectory and include the unmodified trunk scripts and the English assets as shown below. The checkout variable points at a copy of this source. Supply the expected QA address independently from inventory, never from the connection being verified.

```bash
set -eu
umask 077
: "${RATEL_QA_VOICE_IP:?Set the approved QA voice VM address}"
: "${CHECKOUT:?Set the path to the source copy}"
: "${PKGS:?Set the path to the verified offline package directory}"
trial=$(mktemp -d /tmp/ratel-ann-XXXXXXXX)
echo "$trial"
mkdir "$trial/lib" "$trial/t1"
cp "$PKGS"/*.deb "$trial/lib/"
cp -R "$CHECKOUT/network/voice/announcements/." "$trial/t1/"
cp -R "$CHECKOUT/network/voice-prompts/en" "$trial/t1/"
cp "$CHECKOUT/network/voice/stack/trunk/"{kamailio_trunk.cfg,trunk_init.sh} "$trial/t1/"
(cd "$trial/t1" && export RATEL_QA_VOICE_IP && bash qa/run.sh)
```

The runner checks host, operator, ownership, checksums, local images, network namespace and route table. It uses two CPU- and memory-limited temporary containers sharing just loopback. The test generates synthetic SIP and audio. The only exported recording is the decoded lab prompt. The runner removes its own containers on exit. Retain the test report and decoded sample, then clean up the printed staging directory.

## Before production

The lab proves playback with synthetic endpoints. It does not verify the behaviour of commercial phones, radio bearers, live carrier reason headers, production billing or SMS delivery. The originating proxy fixture is not a replacement for the deployed P-CSCF or S-CSCF. A rollout needs a reviewed hook into the live originating path, an isolated media relay, fixed trusted peer addresses, codec entitlement confirmation and supervised handset tests. Verify both directions of release, accurate failure records, zero debits, cancellation during playback and handset behaviour when a network sends 183 already. Keep airtime announcements off while charging is disabled. This work does not correct silent answered calls or lingering call sessions.
