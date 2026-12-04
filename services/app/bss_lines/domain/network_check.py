"""Does the network give a line what RatelBSS says it should? (RatelLink `link_get_line`.)

Pure rules: no database, no network, no clock. The caller reads RatelLink's view of the line and
hands it here with the line's state and plan; the answer is a list of differences, empty when they
agree.

What each RatelBSS state expects of RatelLink (PRODUCT_RULES.md, line lifecycle):

- awaiting_activation, suspended, terminated: not in service (RatelLink says `provisioned`, or
  has never heard of the IMSI).
- active: in service, the line's number, the ims APN, the internet APN at the plan's speeds.
- out_of_data: in service with the ims APN; the internet APN at the plan's slow speeds when the plan
  slows, or no internet APN when it stops.
- expired: in service with the ims APN and no internet APN (decided 2026-11-30). A line that expired
  before that was deactivated, so it shows `not_in_service` until it is renewed.

Speeds are compared only where the internet APN is expected: RatelLink keeps the last speeds it
wrote when the internet is turned off. RatelLink reports what it last wrote, not what the phone
has now: a change reaches the phone at its next attach (CHG-6).

"The internet APN" here is the data APN. It was named `internet` until 2026-12-04 and is now
`ratelplus.net` (ADR 0017); RatelLink may report either name while the rename is under way.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import StrEnum

from app.bss_lines.domain.state_machine import LineState

DATA_APNS = ("ratelplus.net", "internet")  # the data APN, new name first (ADR 0017)
IMS = "ims"


class Difference(StrEnum):
    NOT_IN_SERVICE = "not_in_service"  # RatelBSS expects service, RatelLink gives none
    IN_SERVICE = "in_service"  # RatelLink gives service RatelBSS does not expect
    NUMBER = "number"  # RatelLink has another number for the SIM
    NO_CALLS = "no_calls"  # no ims APN: no calls or texts
    INTERNET_ON = "internet_on"  # the internet APN is there and should not be
    INTERNET_OFF = "internet_off"  # the internet APN is missing and should be there
    SPEEDS = "speeds"  # the internet APN's speeds are not the ones expected


@dataclass(frozen=True)
class NetworkView:
    """RatelLink's view of one line. `status` None: RatelLink has never heard of the IMSI."""

    status: str | None
    msisdn: str | None
    apns: tuple[str, ...]
    ue_ip: str | None
    speed_ul_mbps: float | None
    speed_dl_mbps: float | None


@dataclass(frozen=True)
class PlanSpeeds:
    speed_ul_mbps: float
    speed_dl_mbps: float
    slow_ul_mbps: float | None
    slow_dl_mbps: float | None
    on_exhaustion: str  # slow | stop


_OFF_NETWORK = (LineState.AWAITING_ACTIVATION, LineState.SUSPENDED, LineState.TERMINATED)


def _same(a: float | None, b: float | None) -> bool:
    return a is not None and b is not None and math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-9)


def differences(
    state: LineState, msisdn: str, plan: PlanSpeeds, view: NetworkView
) -> list[Difference]:
    """What differs between the line's state in RatelBSS and RatelLink's view. Empty: they agree."""
    in_service = view.status == "active"
    if state in _OFF_NETWORK:
        return [Difference.IN_SERVICE] if in_service else []
    if not in_service:
        return [Difference.NOT_IN_SERVICE]

    found: list[Difference] = []
    if view.msisdn is not None and view.msisdn != msisdn:
        found.append(Difference.NUMBER)
    if IMS not in view.apns:
        found.append(Difference.NO_CALLS)

    speeds: tuple[float | None, float | None] | None  # None: no internet APN expected
    if state is LineState.ACTIVE:
        speeds = (plan.speed_ul_mbps, plan.speed_dl_mbps)
    elif state is LineState.OUT_OF_DATA and plan.on_exhaustion == "slow":
        speeds = (plan.slow_ul_mbps, plan.slow_dl_mbps)
    else:  # out of data on a plan that stops, or expired
        speeds = None

    has_internet = any(apn in DATA_APNS for apn in view.apns)
    if speeds is None:
        if has_internet:
            found.append(Difference.INTERNET_ON)
    elif not has_internet:
        found.append(Difference.INTERNET_OFF)
    elif not (_same(view.speed_ul_mbps, speeds[0]) and _same(view.speed_dl_mbps, speeds[1])):
        found.append(Difference.SPEEDS)
    return found
