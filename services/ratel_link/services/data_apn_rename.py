"""Rename the data APN from `internet` to `ratelplus.net` in RatelCore and RatelLink (ADR 0017).

Run once with `python -m ratel_link.admin_cli rename-data-apn` (a dry run: counts only), then
again with `--apply`. Each subscriber's data session is renamed where it stands, one atomic update
per document: same position (first), fixed address, speeds and rules. A hand-added
`ratelplus.net` copy (the 2026-12-04 test) is removed first. RatelLink's own line records are
renamed the same way. Running it again finds nothing and changes nothing.

A phone still set to APN `internet` is refused at its next attach once its subscriber is renamed,
so those phones change to `ratelplus.net` in the same window. The change reaches each phone at its
next attach; phones attached now keep their session until then.

Reports counts only, never IMSIs.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from common.logging import log_event
from ratel_link.domain.subscriber import DATA_APN, OLD_DATA_APN
from ratel_link.repositories.ports import LineStateRepository, SubscriberRepository

log = logging.getLogger("ratel.link.lines")


@dataclass(frozen=True, slots=True)
class RenameReport:
    subscribers_found: int  # subscriber documents whose data session is still `internet`
    subscribers_renamed: int
    lines_found: int  # RatelLink line records that still list `internet`
    lines_renamed: int


def rename_data_apn(
    subscribers: SubscriberRepository, lines: LineStateRepository, apply: bool
) -> RenameReport:
    imsis = subscribers.imsis_with_old_data_apn()
    lines_found = lines.count_with_apn(OLD_DATA_APN)
    if not apply:
        return RenameReport(len(imsis), 0, lines_found, 0)
    renamed = sum(1 for imsi in imsis if subscribers.rename_data_session(imsi))
    lines_renamed = lines.rename_apn(OLD_DATA_APN, DATA_APN)
    report = RenameReport(len(imsis), renamed, lines_found, lines_renamed)
    log_event(
        log,
        logging.INFO,
        "data_apn.renamed",
        subscribers_found=report.subscribers_found,
        subscribers_renamed=report.subscribers_renamed,
        lines_renamed=report.lines_renamed,
    )
    return report
