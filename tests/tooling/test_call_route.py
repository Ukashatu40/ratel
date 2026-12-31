"""The carrier route of a call reaches the S-CSCF's call row, and nothing else can write it.

Offline guardrails on the voice configs. The behaviour is checked with a real Kamailio by two
tests run by hand: network/voice/interconnect/test_trunk_route.py (the trunk gateway) and
network/voice/call-route/test_route_record.py (the S-CSCF).
"""

import re
from pathlib import Path

VOICE = Path(__file__).resolve().parents[2] / "network" / "voice"
TRUNK = (VOICE / "stack" / "trunk" / "kamailio_trunk.cfg").read_text()
INIT = (VOICE / "stack" / "trunk" / "trunk_init.sh").read_text()
SCSCF = (VOICE / "stack" / "scscf" / "kamailio_scscf.cfg").read_text()
ANNOUNCE = (VOICE / "announcements" / "announcements.cfg").read_text()
COLUMN = (VOICE / "scscf-acc" / "acc-route-column.sql").read_text()
HEADER = "X-Ratel-Route"


def block(text: str, name: str) -> str:
    m = re.search(rf"^{re.escape(name)}\s*\{{\n(.*?)\n\}}\n", text, re.S | re.M)
    assert m, name
    return m[1]


def test_the_trunk_names_the_carrier_on_every_kind_of_answer() -> None:
    out = block(TRUNK, "onreply_route[REPLY_OUT]")
    assert f'append_hf("{HEADER}: $var(route)\\r\\n");' in out
    assert f'append_hf("{HEADER}: $var(route)=$rs\\r\\n");' in out
    # The two answers Kamailio writes itself would lose the header: the trunk sends them.
    failed = block(TRUNK, "failure_route[FAILED]")
    assert f'append_to_reply("{HEADER}: $avp(route)=408\\r\\n");' in failed
    assert f'append_to_reply("{HEADER}: $avp(route)=503\\r\\n");' in failed
    assert 't_reply("500", "$T_rpl($rr)");' in failed
    assert "if ($avp(route) != $null) {" in failed  # outgoing calls only


def test_only_the_trunk_writes_the_header() -> None:
    for name in ("onreply_route[REPLY]", "onreply_route[REPLY_OUT]"):
        assert block(TRUNK, name).lstrip().split("\n")[0].strip() in (
            f'remove_hf("{HEADER}");',
            "# A route header is ours to write; one from the far side is never passed on.",
        )
        assert f'remove_hf("{HEADER}");' in block(TRUNK, name)
    inbound = block(TRUNK, "route[INBOUND]")
    assert inbound.index(f'remove_hf("{HEADER}");') < inbound.index(
        f'append_hf("{HEADER}: $var(route)'
    )


def test_carrier_names_are_filled_in_and_cannot_stop_the_trunk() -> None:
    for side in "AB":
        assert f"CARRIER_NAME_{side}" in TRUNK
        assert f'-e "s#CARRIER_NAME_{side}#' in INIT
        assert f"${{TRUNK_CARRIER_NAME_{side}:-{side}}}" in INIT  # unset: a label, not a failure
    assert "'^[A-Za-z0-9]{1,12}$'" in INIT


def test_the_scscf_believes_only_the_trunk_and_keeps_the_header_from_phones() -> None:
    new_call = block(SCSCF, "route[RATEL_ROUTE_IN]")
    assert '$route_uri =~ "sip:orig@.*"' in new_call  # nothing from the originating side
    assert new_call.rstrip().endswith(f'remove_hf("{HEADER}");')
    answer = block(SCSCF, "route[RATEL_ROUTE_SEEN]")
    assert "if ($avp(ratel_pstn) == 1) {" in answer  # only calls handed to the trunk
    assert answer.rstrip().endswith(f'remove_hf("{HEADER}");')
    assert "$avp(ratel_pstn) = 1;" in block(SCSCF, "route[PSTN]")
    assert block(SCSCF, "onreply_route[orig_reply]").lstrip().startswith("route(RATEL_ROUTE_SEEN);")
    assert "route(RATEL_ROUTE_SEEN);" in block(ANNOUNCE, "onreply_route[ANN_GATEWAY_PROGRESS]")


def test_every_call_handed_to_the_trunk_has_an_answer_route() -> None:
    """route[PSTN] relays and exits before upstream arms its answer route, and the voice prompts
    arm theirs only for the calls they cover. On 2026-12-31 that left most outgoing calls with no
    route in their row and the header going on to the phone."""
    arm = 't_on_reply("RATEL_GATEWAY_REPLY");'
    assert block(SCSCF, "onreply_route[RATEL_GATEWAY_REPLY]").strip() == "route(RATEL_ROUTE_SEEN);"
    pstn = block(SCSCF, "route[PSTN]")
    marked = pstn.index("$avp(ratel_pstn) = 1;")
    # Armed for every call: straight after the mark, on its own line, outside any condition.
    assert pstn[marked:].split("\n")[1].strip() == arm
    assert (
        pstn.index(arm)
        < pstn.index("#!ifdef RATEL_ANNOUNCEMENTS")
        < pstn.index("t_relay();", marked)
    )
    # And again wherever a failure route sends the call to a gateway.
    for name in ("failure_route[TRF_failure]", "failure_route[PSTN_failure]"):
        again = block(SCSCF, name)
        assert again.index(arm) < again.index("t_relay();")
    assert "$avp(ratel_pstn) = 1;" in block(SCSCF, "failure_route[TRF_failure]")


def test_the_row_gets_the_route_and_the_column_exists_for_it() -> None:
    assert ';route=$avp(ratel_route)")' in SCSCF
    for table in ("acc", "missed_calls"):
        assert re.search(
            rf"ALTER TABLE {table}\s+ADD COLUMN route VARCHAR\(96\) NOT NULL DEFAULT '';", COLUMN
        )
