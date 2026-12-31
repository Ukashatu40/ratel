"""The one-time registration offer, independent of the retail purchase price."""

DATA_GB = 3
DATA_BYTES = DATA_GB * 1_000_000_000
VALIDITY_DAYS = 7
AIRTIME_KOBO = 50_000


def eligible_profile(state: str, data_bytes: int, validity_days: int) -> bool:
    return state == "on_sale" and data_bytes == DATA_BYTES and validity_days == VALIDITY_DAYS
