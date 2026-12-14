"""BIA's NIN API, against a stub transport. Never calls BIA; synthetic values only."""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from app.bss_lines.services.bia_client import PHOTO_MAX, BiaClient, BiaError

NIN = "00000000000"
KEY = "test-key-not-real"


def stub(monkeypatch: pytest.MonkeyPatch, status: int, body: Any, seen: list | None = None) -> None:
    def post(url: str, **kwargs: Any) -> httpx.Response:
        if seen is not None:
            seen.append((url, kwargs))
        if isinstance(body, Exception):
            raise body
        content = body if isinstance(body, bytes) else None
        return httpx.Response(status, content=content, json=None if content else body)

    monkeypatch.setattr("app.bss_lines.services.bia_client.httpx.post", post)


def found(**data: Any) -> dict[str, Any]:
    person = {
        "firstName": "Test",
        "middleName": "",
        "lastName": "Person",
        "dateOfBirth": "1990-02-01",
        "gender": "x",
        "phone": "00000000000",
        "address": "synthetic",
        "photo": "synthetic",
    }
    return {"status": "success", "matched": True, "data": person | data}


def test_it_posts_the_nin_with_the_key_as_bearer(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list = []
    stub(monkeypatch, 200, found(), seen)
    BiaClient("https://bia.example.test/", KEY).lookup(NIN)
    url, kwargs = seen[0]
    assert url == "https://bia.example.test/api/v1/verify"
    assert kwargs["json"] == {"nin": NIN}
    assert kwargs["headers"] == {"Authorization": f"Bearer {KEY}"}


def test_a_match_returns_the_whole_record(monkeypatch: pytest.MonkeyPatch) -> None:
    stub(monkeypatch, 200, found())
    identity = BiaClient("https://bia.example.test", KEY).lookup(NIN)
    assert identity is not None
    assert vars(identity) == {
        "first_name": "Test",
        "middle_name": "",
        "last_name": "Person",
        "date_of_birth": "1990-02-01",
        "gender": "x",
        "phone": "00000000000",
        "address": "synthetic",
        "photo": "synthetic",
    }
    assert "Test" not in repr(identity) and "synthetic" not in repr(identity)


def test_fields_are_cut_to_what_the_database_holds(monkeypatch: pytest.MonkeyPatch) -> None:
    stub(monkeypatch, 200, found(address="a" * 600, gender=None, photo="p" * (PHOTO_MAX + 1)))
    identity = BiaClient("https://bia.example.test", KEY).lookup(NIN)
    assert identity is not None
    assert len(identity.address) == 500
    assert identity.gender == ""
    assert identity.photo == ""  # too large to keep: dropped whole, never cut into a broken image


@pytest.mark.parametrize(
    "body",
    [{"status": "success", "matched": False}, {"status": "failed"}, {"status": "success"}],
)
def test_no_match_is_none(monkeypatch: pytest.MonkeyPatch, body: dict) -> None:
    stub(monkeypatch, 200, body)
    assert BiaClient("https://bia.example.test", KEY).lookup(NIN) is None


@pytest.mark.parametrize(
    ("status", "body"),
    [
        (400, {"error": "InvalidRequest", "message": "synthetic 00000000000"}),
        (401, {"error": "Unauthorized"}),
        (200, {"error": "InsufficientBalance"}),
        (500, {}),
        (502, b"<html>bad gateway</html>"),
        (200, ["unexpected"]),
        (200, {"status": "success", "matched": True}),
        (0, httpx.ConnectTimeout("synthetic")),
    ],
)
def test_failures_raise_without_personal_data(
    monkeypatch: pytest.MonkeyPatch, status: int, body: Any
) -> None:
    stub(monkeypatch, status, body)
    with pytest.raises(BiaError) as raised:
        BiaClient("https://bia.example.test", KEY).lookup(NIN)
    assert NIN not in str(raised.value) and KEY not in str(raised.value)
    assert "synthetic" not in str(raised.value)
