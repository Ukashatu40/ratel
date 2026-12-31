"""Configuration settings for the RatelMeter agent (core-up / voice)."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Agent settings loaded from environment or defaults."""

    model_config = SettingsConfigDict(
        env_prefix="METER_AGENT_",
        case_sensitive=False,
    )

    mode: str = "data"  # "data" on core-up, "call" on voice
    ratel_link_base_url: str = "http://127.0.0.1:4010"
    # No default for either key: a missing key must stop the agent, not send a made-up one.
    ratel_link_api_key: SecretStr
    meter_api_base_url: str = "http://127.0.0.1:18082"
    api_key: SecretStr
    spool_dir: Path = Path("/var/spool/ratel-meter")
    # Read counters from a recorded file instead of running nft (tests and replays only).
    snapshot_path: Path | None = None
    # The counting table that deploy/core-up/ratel-meter.nft loads, and how to read it.
    nft_path: Path = Path("/usr/sbin/nft")
    nft_family: str = "inet"
    nft_table: str = "ratel_meter"
    nft_up_set: str = "up"
    nft_down_set: str = "down"
    nft_timeout_seconds: float = 10.0
    interval_seconds: int = 300
    log_level: str = "INFO"


class CallSettings(BaseSettings):
    """Settings for call mode on the voice VM. It talks to the RatelMeter API only, so unlike the
    data mode it needs no RatelLink key; the API key still has no default."""

    model_config = SettingsConfigDict(
        env_prefix="METER_AGENT_", case_sensitive=False, extra="ignore"
    )

    meter_api_base_url: str = "http://127.0.0.1:18082"
    api_key: SecretStr
    spool_dir: Path = Path("/var/spool/ratel-meter")
    # The fixed command that prints the new rows (deploy/voice/ratel-call-export.sh).
    call_export_command: str = "/usr/bin/sudo -n /usr/local/sbin/ratel-call-export"
    call_interval_seconds: int = 60
    # Rows younger than this are left for the next pass, so the rows of one call arrive together.
    call_settle_seconds: int = 10
    # An answered call with no BYE after this long is dropped and counted (default: 6 hours).
    call_open_max_seconds: int = 21_600
    log_level: str = "INFO"


class GateSettings(BaseSettings):
    """Settings for gate mode on core-up (ADR 0016): stop the internet of the lines bss-app lists.

    It reads the same env file as data mode: the same two keys and base URLs, plus its own GATE_
    settings. `off` is the default, so installing the service blocks nobody until it is set."""

    model_config = SettingsConfigDict(
        env_prefix="METER_AGENT_", case_sensitive=False, extra="ignore"
    )

    ratel_link_base_url: str = "http://127.0.0.1:4010"
    ratel_link_api_key: SecretStr
    meter_api_base_url: str = "http://127.0.0.1:18082"
    api_key: SecretStr
    gate_mode: Literal["off", "report", "enforce"] = "off"
    gate_interval_seconds: int = Field(default=30, ge=10, le=3600)
    # The RatelPay host's IPv4 addresses, comma separated: a blocked phone may still reach them on
    # HTTPS to buy a bundle. Real addresses only in /etc/ratel-meter/ratel-meter.env.
    gate_allow_addresses: str = ""
    gate_free_portal: bool = False
    # The table that deploy/core-up/ratel-gate.nft loads.
    nft_path: Path = Path("/usr/sbin/nft")
    nft_timeout_seconds: float = 10.0
    gate_family: str = "inet"
    gate_table: str = "ratel_gate"
    gate_blocked_set: str = "blocked"
    gate_allowed_set: str = "allowed"
    log_level: str = "INFO"
