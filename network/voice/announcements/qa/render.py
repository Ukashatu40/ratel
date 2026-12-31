"""Exercise the same originating and last-branch routes that ship to IMS."""

from pathlib import Path

root = Path(__file__).resolve().parents[1]
full = (root / "kamailio_scscf.cfg").read_text()
base = (root / "qa/front.cfg").read_text()


def route(name):
    start = full.index(name + "\n") if (name + "\n") in full else full.index(name + " {")
    return full[start : full.index("\n}", start) + 2] + "\n"


# Terminating lookup and HSS are synthetic. Both original destinations are local.
print(base)  # noqa: T201
for name in [
    "route[FINAL_ORIG]",
    "onreply_route[orig_reply]",
    "route[RATEL_ROUTE_SEEN]",
    "onreply_route[RATEL_GATEWAY_REPLY]",
    "route[PSTN]",
    "failure_route[TRF_failure]",
    "failure_route[PSTN_failure]",
]:
    print(route(name).replace("172.22.0.40:5060", "127.0.0.60:5060"))  # noqa: T201
