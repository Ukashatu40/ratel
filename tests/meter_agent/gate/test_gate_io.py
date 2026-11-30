"""The gate's two outside edges: reading bss-app's list, and running nft (ADR 0016)."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

import httpx
import pytest

from services.meter_agent.gate import GateApplyError, HttpDataBlocks, NftablesGateApplier

KEY = "not-a-real-meter-key"  # synthetic
GOOD = {"version": "0123456789abcdef", "count": 2, "imsis": ["621000000000002", "621000000000001"]}


def _blocks(handler: Any) -> HttpDataBlocks:
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return HttpDataBlocks("https://bss.example.test/", KEY, client=client)


def test_reads_the_list_with_the_key() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=GOOD)

    got = _blocks(handler).fetch()
    assert got is not None
    assert got.imsis == ("621000000000001", "621000000000002")
    assert seen[0].url == "https://bss.example.test/v1/data-blocks"
    assert seen[0].headers["authorization"] == f"Bearer {KEY}"


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(401, json={"error": "unauthorized"}),
        httpx.Response(500, text="oops"),
        httpx.Response(200, text="not json"),
        httpx.Response(200, json=[]),
        httpx.Response(200, json={"version": 1, "imsis": []}),
        httpx.Response(200, json={"version": "v", "imsis": ["62100"]}),
        httpx.Response(200, json={"version": "v", "imsis": ["10.45.0.1"]}),
    ],
    ids=["401", "500", "not-json", "list", "bad-version", "short-imsi", "address"],
)
def test_anything_doubtful_reads_as_nothing(response: httpx.Response) -> None:
    assert _blocks(lambda _r: response).fetch() is None


def test_a_network_error_reads_as_nothing_and_the_key_is_not_logged(
    caplog: pytest.LogCaptureFixture,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    assert _blocks(handler).fetch() is None
    assert KEY not in caplog.text


def _runner(returncode: int, seen: list[dict[str, Any]]) -> Any:
    def run(argv: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        seen.append({"argv": argv, **kwargs})
        return subprocess.CompletedProcess(argv, returncode, "", "")

    return run


def test_nft_gets_the_script_on_standard_input_never_a_shell() -> None:
    seen: list[dict[str, Any]] = []
    NftablesGateApplier(nft_path=Path("/usr/sbin/nft"), runner=_runner(0, seen)).apply("flush\n")
    assert seen[0]["argv"] == ["/usr/sbin/nft", "-f", "-"]
    assert seen[0]["input"] == "flush\n"
    assert "shell" not in seen[0]


def test_nft_refusing_is_an_error() -> None:
    with pytest.raises(GateApplyError):
        NftablesGateApplier(runner=_runner(1, [])).apply("flush\n")


def test_no_nft_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(GateApplyError):
        NftablesGateApplier(nft_path=tmp_path / "no-such-nft").apply("flush\n")
