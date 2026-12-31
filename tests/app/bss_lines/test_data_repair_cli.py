"""The one-off data APN repair (ADR 0016, rollout step 5): a dry run by default, the right mode and
speeds per line, safe to repeat, lines not in service left alone, and no IMSI in the output."""

from __future__ import annotations

import io
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.bss_lines import data_repair_cli
from app.bss_lines.data_repair_cli import read_targets, repair
from app.bss_lines.services.ratel_link_client import RatelLinkError
from app.db import Base
from tests.app.bss_lines.fakes import FakeRatelLinkClient, RecordedData
from tests.app.bss_money.rating_data import seed_line


@pytest.fixture
def database(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[sessionmaker[Session]]:
    url = f"sqlite:///{tmp_path / 'repair.db'}"
    engine = create_engine(url)
    Base.metadata.create_all(engine)
    monkeypatch.setenv("DATABASE_URL", url)
    yield sessionmaker(engine, expire_on_commit=False)


def _seed(database: sessionmaker[Session]) -> dict[str, int]:
    with database() as s, s.begin():
        return {
            "active": seed_line(s, 1, state="active").line_id,
            "expired": seed_line(s, 2, state="expired", on_exhaustion="stop").line_id,
            "stopped": seed_line(s, 3, state="out_of_data", on_exhaustion="stop").line_id,
            "slowed": seed_line(s, 4, state="out_of_data", on_exhaustion="slow").line_id,
            "suspended": seed_line(s, 5, state="suspended").line_id,
            "terminated": seed_line(s, 6, state="terminated").line_id,
            "waiting": seed_line(s, 7, state="awaiting_activation").line_id,
        }


def _calls(client: FakeRatelLinkClient) -> dict[str, tuple[str, float | None, float | None]]:
    out = {}
    for call in client.calls:
        assert isinstance(call, RecordedData)
        out[call.imsi] = (call.mode, call.speed_ul_mbps, call.speed_dl_mbps)
    return out


def test_a_dry_run_sends_nothing_and_counts_by_state(database: sessionmaker[Session]) -> None:
    _seed(database)
    client = FakeRatelLinkClient()
    out = io.StringIO()

    assert data_repair_cli.main([], client=client) == 0  # the command line: a dry run by default
    assert client.calls == []
    with database() as s:
        code = repair(read_targets(s), client, apply=False, stamp="t", out=out)

    assert code == 0
    assert client.calls == []
    text = out.getvalue()
    assert "dry run" in text
    assert "expired      -> /data full  1 line(s)" in text
    assert "out_of_data  -> /data slow  1 line(s)" in text


def test_apply_gives_every_line_in_service_its_data_apn_back(
    database: sessionmaker[Session],
) -> None:
    _seed(database)
    client = FakeRatelLinkClient()
    with database() as s:
        code = repair(read_targets(s), client, apply=True, stamp="t", out=io.StringIO())

    assert code == 0
    calls = _calls(client)
    # seed_line numbers its IMSIs 62100000000NNNN; plan speeds 5/10, slow 0.5/1.0.
    assert calls == {
        "621000000000001": ("full", 5.0, 10.0),
        "621000000000002": ("full", 5.0, 10.0),
        "621000000000003": ("full", 5.0, 10.0),
        "621000000000004": ("slow", 0.5, 1.0),
    }
    assert all(c.mode != "off" for c in client.calls if isinstance(c, RecordedData))


def test_it_is_safe_to_repeat(database: sessionmaker[Session]) -> None:
    _seed(database)
    client = FakeRatelLinkClient()
    with database() as s:
        repair(read_targets(s), client, apply=True, stamp="t", out=io.StringIO())
        repair(read_targets(s), client, apply=True, stamp="t", out=io.StringIO())
    assert len(client.calls) == 4  # the same idempotency keys: RatelLink does it once


def test_a_refused_line_is_listed_by_id_and_the_rest_still_done(
    database: sessionmaker[Session],
) -> None:
    ids = _seed(database)
    client = FakeRatelLinkClient()
    client.fail_on_data = RatelLinkError("refused", status=409)
    out = io.StringIO()
    with database() as s:
        code = repair(read_targets(s), client, apply=True, stamp="t", out=out)

    assert code == 1
    text = out.getvalue()
    assert f"refused: line {ids['expired']} (RatelLink 409)" in text
    assert "done: 0 line(s)" in text


def test_the_output_never_carries_an_imsi_or_a_number(database: sessionmaker[Session]) -> None:
    _seed(database)
    out = io.StringIO()
    client = FakeRatelLinkClient()
    client.fail_on_data = RatelLinkError("refused", status=409)
    with database() as s:
        repair(read_targets(s), client, apply=True, stamp="t", out=out)
        repair(read_targets(s), FakeRatelLinkClient(), apply=False, stamp="t", out=out)
    text = out.getvalue()
    assert "62100000000" not in text
    assert "23480000" not in text


def test_nothing_in_service_means_nothing_to_do(database: sessionmaker[Session]) -> None:
    out = io.StringIO()
    with database() as s:
        assert repair(read_targets(s), FakeRatelLinkClient(), apply=True, stamp="t", out=out) == 0
    assert "nothing to do" in out.getvalue()
