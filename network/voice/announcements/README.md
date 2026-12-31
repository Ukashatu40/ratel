# English voice announcements

The S-CSCF can send a failed originating call to a private English announcement endpoint. Two gates protect existing deployments. The route import is optional and the runtime switch starts at zero. No change to the production IMS compose project, P-CSCF, trunk, SMS, policy or charging configuration is required.

## Call handling

The original destination must have failed before a pre-answer prompt is eligible. The caller receives SIP 183 with send-only audio followed by a failure. The media endpoint never sends a 200 to an INVITE. A 200 to a CANCEL acknowledges only that cancellation. This is [SIP early media](https://www.rfc-editor.org/rfc/rfc3960.html#section-1). The announcements need an eligible octet-aligned AMR or AMR-WB offer. Unsupported offers keep the failure result.

| Evidence | English message |
| --- | --- |
| 480 with Q.850 cause 20 | Number unreachable |
| 486 or 600 with cause 17 | Line busy |
| 404 or 484 with cause 1 or 28 | Invalid number |
| 480, 408 or 486 with cause 19 | No answer |
| Ambiguous 404, 408, 480, 484, 486, 500, 502, 503 or 504 | Call cannot be completed |
| Lab only, explicit local prepaid denial for insufficient balance | Please recharge |
| Lab only, explicit paid limit on an answered call | One minute remaining, caller only |

The first four use downstream failure evidence based on [RFC 3398](https://www.rfc-editor.org/rfc/rfc3398.html#section-7.2.4.1). No subscriber header selects a file. An ambiguous failure such as a 480 without a usable cause must not claim that a phone was switched off. Q.850 handling currently accepts a single leading Q.850 reason with cause first. A different header layout may produce generic feedback. Kamailio's default [503 mapping](https://www.kamailio.org/docs/modules/5.8.x/modules/tm.html#tm.p.remap_503_500) may expose 500 upstream. The fixture compares both paths with this default intact.

The [English recordings](../../voice-prompts/en/transcripts.json) use a synthetic English voice. The prompts are levelled, split and trimmed from one Sound recording. The same clean reading of “Please try again later” is reused. Each WAV is 16 kHz mono PCM16. There is no external speech service on the call path.

## Components and boundaries

- `announcements.cfg` provides Kamailio hooks. Arm the initial eligible originating INVITE once. Observe provisional replies before changing SDP. Run the failure hook only after all ordinary destinations have failed. Never take ownership of the existing prepaid teardown, media cleanup or carrier retry logic. The fixture extracts the originating and last-failure routes from the S-CSCF template, uses synthetic location lookup and runs the repository trunk unchanged.
- Prior provisional SDP suppresses local playback, even if the carrier sent silence. Cancellation, emergency and short numbers, a successful answer, in-dialog traffic, decline, required 100rel or preconditions and non-INVITE traffic are excluded. When the local service is absent the short branch timer restores the failure code. Playback duration is bounded by the branch timer.
- `server.py` accepts SIP only from the pinned S-CSCF socket in IMS mode or the lab proxy in trial mode. A single configured IMS media anchor is allowed. The trial binds only to loopback and runs unprivileged. A random private call identity is used on a separate announcement RTPengine. The endpoint caches retransmission results, caps simultaneous sessions, stops on CANCEL and deletes only its own session. `media.py` plays allowlisted files on the relay. Both containers see the same read-only file names.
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
cp "$CHECKOUT/network/voice/stack/scscf/"{kamailio_scscf.cfg,scscf.cfg} "$trial/t1/"
cp "$trial/t1/ims.cfg" "$trial/t1/ratel-ann-enable.cfg"
cp "$trial/t1/announcements.cfg" "$trial/t1/ratel-ann-routes.cfg"
(cd "$trial/t1" && export RATEL_QA_VOICE_IP && bash qa/run.sh)
```

The runner checks host, operator, ownership, checksums, local images, network namespace and route table. It uses two CPU- and memory-limited temporary containers sharing just loopback. The test generates synthetic SIP and audio. The only exported recording is the decoded lab prompt. The runner removes its own containers on exit. Retain the test report and decoded sample, then clean up the printed staging directory.

## Operator rollout and rollback

1. Verify that billing has voice charging off. Check the private bridge, fixed addresses and port range against `ims.cfg` and `server.py`. Select a local, approved, AMR-capable RTPengine image with Python 3.11 or later. Verify the ID against the installed image. Never use host networking.
2. Stage `compose.yaml` beside a read-only `app/` directory with `server.py`, `media.py`, `start.sh`, `health.py` and the checked `en/` directory. Provide `ANN_UID` and `ANN_GID` for a non-root operator and `ANN_IMAGE` for the verified image. Use a separate project and no published ports. Run `docker compose -p ratel-announcements up -d --no-deps --no-build --pull never --wait announcement`. Confirm healthy and check existing service start times.
3. Back up the S-CSCF template and check for drift. Stage `ims.cfg` as `ratel-ann-enable.cfg` and `announcements.cfg` as `ratel-ann-routes.cfg` in its source mount. Parse the candidate template with the deployed include and Kamailio binary before installing it. Preserve the dispatcher, credentials, site settings and startup script.
4. The first route load needs a supervised S-CSCF restart. With memory-only registrations a restart forgets the handsets. Defer it while phones are registered or calls, early dialogs, SMS or pending transactions are present. Keep the old template in place until the approved cutover. Check the peers, dispatcher, template digest, charging state and service counters after startup.
5. Confirm `docker exec scscf kamcmd cfg.get system ratel_announcements` is zero. Enable only after these checks with `docker exec scscf kamcmd cfg.set_now_int system ratel_announcements 1`. Repeat the read to confirm. The shipped setting returns to zero after a restart. Persist a change to `RATEL_ANN_START` in the site copy only after verification.
6. To stop new playbacks, set the runtime integer to zero and restore the zero startup setting. Let any current prompt finish. A full rollback restores the backed-up template in a safe window. Remove the standalone service only after the gateway no longer uses it.

## Scope of verification

The lab verifies the full S-CSCF syntax and exercises the selected originating routes with synthetic endpoints. It cannot establish behaviour on a commercial handset, radio bearer, production billing ledger or carrier. Check both directions of release, zero debits, cancellation and calls where the network sends its own 183 in an authorised handset trial. The failure prompts do not correct silent answered calls or lingering call sessions.
