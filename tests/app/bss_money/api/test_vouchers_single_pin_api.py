"""POST /v1/pay/vouchers/redeem with the PIN alone (ADR 0015), end to end on SQLite.

Cards printed from RatelDesk since 2026-11-29 carry a 16 digit PIN that the customer types alone.
The card is found by the PIN's lookup value; the slow hash is still checked; failures count per
phone number. Older cards keep working with their card number.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import func, select

from app.bss_money.domain.pins import hash_pin, pin_lookup
from app.bss_money.domain.vouchers import (
    VoucherState,
    luhn_check_digit,
    new_card_number,
    new_single_pin,
)
from app.bss_money.models.ledger import LedgerEntry
from app.bss_money.models.vouchers import VoucherPinAttempt
from app.bss_money.repositories.ports import NewVoucher
from app.bss_money.repositories.sql import SqlVoucherRepository
from app.bss_money.services.vouchers import set_batch_state
from app.config import Settings
from app.db import Base
from app.main import create_app
from tests.app.bss_money.rating_data import seed_line
from tests.app.bss_money.vouchers_data import FACE, PATH, issue

URL = "/v1/pay/vouchers/redeem"
KEY = "test-pay-key-not-a-real-key"
AUTH = {"Authorization": f"Bearer {KEY}"}
PIN_KEY = "y" * 40  # synthetic, low entropy on purpose
ONE, TWO = "2348000000001", "2348000000002"


@dataclass(frozen=True)
class Card:
    card_number: str
    pin: str


def _issue_single(session, count: int) -> list[Card]:  # type: ignore[no-untyped-def]
    vouchers = SqlVoucherRepository(session)
    cards = [Card(new_card_number(), new_single_pin()) for _ in range(count)]
    vouchers.add_all(
        [
            NewVoucher(
                c.card_number,
                hash_pin(c.pin),
                FACE,
                "s1",
                None,
                pin_lookup(c.pin, PIN_KEY.encode()),
            )
            for c in cards
        ]
    )
    for step in PATH:
        set_batch_state(vouchers, "s1", step)
    return cards


def _wrong(pin: str) -> str:
    """Another well formed 16 digit PIN (right check digit), so it is counted, not a typo."""
    body = str((int(pin[:15]) + 1) % 10**15).zfill(15)
    return body + luhn_check_digit(body)


class Shop:
    def __init__(self, client: TestClient) -> None:
        self.client = client
        self.factory = client.app.state.session_factory  # type: ignore[attr-defined]
        with self.factory() as session, session.begin():
            seed_line(session, 1)
            seed_line(session, 2)
            self.cards = _issue_single(session, 3)
            self.old = issue(session, batch="old", count=1)[0]

    def redeem(self, msisdn: str, pin: str, card: str | None = None) -> tuple[int, dict]:  # type: ignore[type-arg]
        body = {"msisdn": msisdn, "pin": pin} | ({} if card is None else {"card_number": card})
        response = self.client.post(URL, json=body, headers=AUTH)
        return response.status_code, response.json()

    def scalar(self, statement):  # type: ignore[no-untyped-def]
        with self.factory() as session:
            return session.scalar(statement)


def _app(tmp_path: Path, pin_key: str | None):  # type: ignore[no-untyped-def]
    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'bss.db'}",  # type: ignore[arg-type]
        pay_api_key=KEY,  # type: ignore[arg-type]
        voucher_pin_key=None if pin_key is None else SecretStr(pin_key),
    )
    app = create_app(settings)
    Base.metadata.create_all(app.state.engine)
    return app


@pytest.fixture(autouse=True)
def _cheap_hashes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.bss_money.domain.pins._N", 2**10)


@pytest.fixture
def shop(tmp_path: Path) -> Iterator[Shop]:
    with TestClient(_app(tmp_path, PIN_KEY)) as client:
        yield Shop(client)


def test_the_pin_alone_recharges_and_a_second_try_says_it_was_used(shop: Shop) -> None:
    pin = shop.cards[0].pin
    assert shop.redeem(ONE, pin) == (
        200,
        {"amount_kobo": FACE, "balance_kobo": FACE, "replayed": False},
    )
    assert shop.redeem(ONE, pin) == (
        200,
        {"amount_kobo": FACE, "balance_kobo": FACE, "replayed": True},
    )
    assert shop.scalar(select(func.count(LedgerEntry.entry_id))) == 1


def test_a_card_used_by_one_number_is_refused_for_another(shop: Shop) -> None:
    pin = shop.cards[0].pin
    assert shop.redeem(ONE, pin)[0] == 200
    status, body = shop.redeem(TWO, pin)
    assert status == 400 and body["error"]["code"] == "voucher_refused"


def test_wrong_pins_count_per_phone_number_and_the_sixth_is_stopped(shop: Shop) -> None:
    wrong = _wrong(shop.cards[0].pin)
    for _ in range(5):
        assert shop.redeem(ONE, wrong)[0] == 400
    assert shop.redeem(ONE, shop.cards[1].pin)[0] == 429  # even the right PIN, for an hour
    assert shop.redeem(TWO, shop.cards[1].pin)[0] == 200  # another number is not held up
    assert shop.scalar(select(func.count(VoucherPinAttempt.attempt_id))) == 5


def test_a_typo_is_told_apart_and_not_counted(shop: Shop) -> None:
    pin = shop.cards[0].pin
    typo = pin[:-1] + str((int(pin[-1]) + 1) % 10)  # wrong check digit
    assert shop.redeem(ONE, typo)[0] == 422
    assert shop.redeem(ONE, pin[:15])[0] == 422  # 15 digits
    assert shop.scalar(select(func.count(VoucherPinAttempt.attempt_id))) == 0


def test_a_card_not_on_sale_is_refused_like_any_other_failure(shop: Shop) -> None:
    with shop.factory() as session, session.begin():
        set_batch_state(SqlVoucherRepository(session), "s1", VoucherState.LOCKED)
    assert shop.redeem(ONE, shop.cards[0].pin)[0] == 400


def test_older_cards_still_work_with_their_card_number(shop: Shop) -> None:
    status, body = shop.redeem(ONE, shop.old.pin, card=shop.old.card_number)
    assert (status, body["replayed"]) == (200, False)


def test_without_the_key_a_pin_alone_is_not_available(tmp_path: Path) -> None:
    with TestClient(_app(tmp_path, None)) as client:
        response = client.post(URL, json={"msisdn": ONE, "pin": new_single_pin()}, headers=AUTH)
    assert response.status_code == 503
