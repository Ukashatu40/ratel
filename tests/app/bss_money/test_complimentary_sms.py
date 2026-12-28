from datetime import UTC, datetime

import pytest

from app.bss_money.domain.money_sms import complimentary_sms


def test_ultra_notice_uses_wat_and_the_grant_bucket() -> None:
    notice = complimentary_sms(
        bucket_id=32,
        offer_name="Ratel Ultra",
        data_bytes=10**12,
        valid_to=datetime(2027, 1, 27, 16, 45, 25, tzinfo=UTC),
    )
    assert notice.dedupe_key == "complimentary:32"
    assert (
        notice.text == "Ratelplus added 1 TB of free data to your line. "
        "Ratel Ultra expires on 27 Jan 2027 at 5:45 pm WAT. No airtime was deducted."
    )


@pytest.mark.parametrize("name", ["A" * 80, "One\ncall 123", "Café", "^" * 60, ""])
def test_unsafe_name_never_blocks_a_free_grant(name: str) -> None:
    notice = complimentary_sms(
        bucket_id=2,
        offer_name=name,
        data_bytes=1_250_000_000,
        valid_to=datetime(2026, 12, 31, 23, 2, tzinfo=UTC),
    )
    assert "1.25 GB of free data" in notice.text
    assert "It expires on 1 Jan 2027 at 12:02 am WAT." in notice.text
    assert len(notice.text) <= 160 and notice.text.isascii()
