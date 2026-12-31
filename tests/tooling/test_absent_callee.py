"""A call to one of our numbers whose phone is not registered gets 480 with Q.850 cause 20.

Offline guardrails on the S-CSCF config. The behaviour itself is checked with a real Kamailio by
network/voice/scscf-absent/test_absent_callee.py, run by hand.
"""

import re
from pathlib import Path

VOICE = Path(__file__).resolve().parents[2] / "network" / "voice"
SCSCF = (VOICE / "stack" / "scscf" / "kamailio_scscf.cfg").read_text()
ANNOUNCE = (VOICE / "announcements" / "announcements.cfg").read_text()


def block(name: str) -> str:
    m = re.search(rf"^route\[{name}\]\s*\{{\n(.*?)\n\}}\n", SCSCF, re.S | re.M)
    assert m, name
    return m[1]


def reason_sent() -> str:
    m = re.search(r'append_to_reply\("Reason: (.+?)\\r\\n"\);', block("CALLEE_ABSENT"))
    assert m
    return m[1].replace('\\"', '"')


def test_the_answer_is_480_subscriber_absent() -> None:
    body = block("CALLEE_ABSENT")
    assert 'send_reply("480", "Temporarily Unavailable");' in body
    assert reason_sent() == 'Q.850;cause=20;text="Subscriber absent"'
    # The reply must be sent on the call as it stands: a new transaction cannot be made for a
    # call that was parked while the HSS was asked.
    assert "t_newtran" not in body
    assert body.rstrip().endswith("exit;")


def test_every_failed_unregistered_assignment_gets_it() -> None:
    body = block("UNREG_SAR_REPLY")
    cases = re.split(r"\n\t\t(?=case |default:)", body)
    failed = [c for c in cases if c.startswith(("case -1", "case -2", "default:"))]
    assert len(failed) == 3
    for case in failed:
        assert "route(CALLEE_ABSENT);" in case
    success = next(c for c in cases if c.startswith("case 1"))
    assert "route(term);" in success and "CALLEE_ABSENT" not in success


def test_a_call_with_no_registered_phone_gets_it_and_texts_keep_the_upstream_answer() -> None:
    body = block("FINAL_TERM")
    absent = body.index('if (is_method("INVITE")) {\n\t\t\troute(CALLEE_ABSENT);')
    upstream = body.index("Not Found - destination user not found on this S-CSCF", absent)
    assert absent < upstream


def test_the_announcements_take_the_reason_as_unreachable() -> None:
    # The S-CSCF lower-cases the Reason before it tests it (route[ANN_FAILED]).
    m = re.search(
        r't_check_status\("\^480\$"\) && \$var\(ann_reason\) =~ "(.+?)"\) \{\n'
        r'\s+\$avp\(ann_clip\) = "unreachable";',
        ANNOUNCE,
    )
    assert m
    assert re.search(m[1], reason_sent().lower())
