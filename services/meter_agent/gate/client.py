"""Reads bss-app's `GET /v1/data-blocks` (ADR 0016) with the RatelMeter API key."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

import httpx
from pydantic import SecretStr

from common.logging import log_event

from .rules import is_imsi

log = logging.getLogger("ratel.meter.gate")


@dataclass(frozen=True)
class DataBlocks:
    version: str
    imsis: tuple[str, ...]


class HttpDataBlocks:
    def __init__(
        self,
        base_url: str,
        api_key: SecretStr | str,
        timeout: float = 10.0,
        client: httpx.Client | None = None,
    ) -> None:
        self._url = f"{base_url.rstrip('/')}/v1/data-blocks"
        self._api_key = api_key if isinstance(api_key, SecretStr) else SecretStr(api_key)
        self._timeout = timeout
        self._client = client

    def fetch(self) -> DataBlocks | None:
        """The current list, or None when it could not be read. Never raises, never guesses:
        on any doubt the caller keeps what it already applied."""
        headers = {
            "Authorization": f"Bearer {self._api_key.get_secret_value()}",
            "Accept": "application/json",
        }
        try:
            if self._client is not None:
                response = self._client.get(self._url, headers=headers, timeout=self._timeout)
            else:
                with httpx.Client(timeout=self._timeout) as client:
                    response = client.get(self._url, headers=headers)
        except Exception as exc:  # the key or a URL must never reach the log
            log_event(
                log, logging.WARNING, "meter.gate.blocks_error", error_type=type(exc).__name__
            )
            return None
        if response.status_code != 200:
            log_event(
                log, logging.WARNING, "meter.gate.blocks_refused", status_code=response.status_code
            )
            return None
        try:
            data: Any = response.json()
        except ValueError:
            data = None
        if not isinstance(data, dict):
            return _malformed()
        version, imsis = data.get("version"), data.get("imsis")
        if not isinstance(version, str) or not isinstance(imsis, list):
            return _malformed()
        if not all(is_imsi(i) for i in imsis):
            return _malformed()
        return DataBlocks(version=version, imsis=tuple(sorted(set(imsis))))


def _malformed() -> DataBlocks | None:
    log_event(log, logging.WARNING, "meter.gate.blocks_malformed")
    return None
