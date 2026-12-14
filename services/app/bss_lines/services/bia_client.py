"""BIA's NIN verification API (the NIN check for KYC, decided 2026-12-14).

`POST {base}/api/v1/verify` with `Authorization: Bearer <key>` and `{"nin": "<11 digits>"}`.
Success: `{"status": "success", "matched": true, "data": {firstName, middleName, lastName,
dateOfBirth, gender, phone, address, photo}}`. A key or wallet problem: `{"error", "message"}`.
Every lookup is charged to Ratelplus's BIA wallet.

The whole record leaves this module; services/nin_check.py keeps it only when it matches the
customer. Nothing BIA returns, and never the NIN or the key, is logged: errors carry the HTTP
status or a fixed word, never the reply. Fields are cut to the lengths the database holds.
"""

from __future__ import annotations

from typing import Any

import httpx

from app.bss_lines.domain.nin_match import NimcIdentity


class BiaError(Exception):
    """BIA refused the request or could not be reached. The text has no personal data."""


class BiaClient:
    def __init__(self, base_url: str, api_key: str, *, timeout: float = 20.0) -> None:
        self._url = base_url.rstrip("/") + "/api/v1/verify"
        self._api_key = api_key
        self._timeout = timeout

    def lookup(self, nin: str) -> NimcIdentity | None:
        """NIMC's identity for the NIN, or None when BIA finds no match."""
        try:
            response = httpx.post(
                self._url,
                json={"nin": nin},
                headers={"Authorization": f"Bearer {self._api_key}"},
                timeout=self._timeout,
            )
        except httpx.HTTPError as exc:
            raise BiaError(f"could not reach BIA ({type(exc).__name__})") from None
        try:
            body: Any = response.json()
        except ValueError:
            raise BiaError(f"BIA answered {response.status_code} without JSON") from None
        if not isinstance(body, dict):
            raise BiaError(f"BIA answered {response.status_code} with an unexpected body")
        if body.get("error") or response.status_code >= 400:
            # BIA's error names (for example InvalidRequest) carry no personal data.
            error = body.get("error")
            name = error[:40] if isinstance(error, str) else "error"
            raise BiaError(f"BIA refused the check ({response.status_code}, {name})")
        data = body.get("data")
        if body.get("status") != "success" or body.get("matched") is not True:
            return None
        if not isinstance(data, dict):
            raise BiaError("BIA reported a match without data")
        return NimcIdentity(
            first_name=_text(data, "firstName", 120),
            middle_name=_text(data, "middleName", 120),
            last_name=_text(data, "lastName", 120),
            date_of_birth=_text(data, "dateOfBirth", 20),
            gender=_text(data, "gender", 20),
            phone=_text(data, "phone", 20),
            address=_text(data, "address", 500),
            photo=_text(data, "photo", PHOTO_MAX),
        )


PHOTO_MAX = 512_000  # characters of base64; BIA's photos are about 21 KB, so this is generous


def _text(data: dict[str, Any], key: str, limit: int) -> str:
    value = data.get(key)
    if not isinstance(value, str):
        return ""
    value = value.strip()
    # A photo too large to keep is dropped whole rather than cut into a broken image.
    if key == "photo" and len(value) > limit:
        return ""
    return value[:limit]
