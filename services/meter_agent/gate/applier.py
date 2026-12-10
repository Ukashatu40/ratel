"""Applies an nft script on core-up (ADR 0016): `nft -f -`, the script on standard input."""

from __future__ import annotations

import logging
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

from common.logging import log_event

log = logging.getLogger("ratel.meter.gate")

Runner = Callable[..., "subprocess.CompletedProcess[str]"]


class GateApplyError(RuntimeError):
    """nft refused the script or could not run. Nothing was changed: nft applies all or nothing."""


class NftablesGateApplier:
    def __init__(
        self,
        *,
        nft_path: Path = Path("/usr/sbin/nft"),
        timeout_seconds: float = 10.0,
        runner: Runner | None = None,
    ) -> None:
        if timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")
        self._argv = [str(nft_path), "-f", "-"]
        self._timeout = timeout_seconds
        self._run: Runner = runner or subprocess.run

    def apply(self, script: str) -> None:
        try:
            # A fixed argument list, never a shell. The script holds only checked addresses.
            done: Any = self._run(
                self._argv,
                input=script,
                capture_output=True,
                text=True,
                timeout=self._timeout,
                check=False,
            )
        except FileNotFoundError as exc:
            raise GateApplyError("The nft executable was not found") from exc
        except subprocess.TimeoutExpired as exc:
            raise GateApplyError("nft did not answer in time") from exc
        except OSError as exc:
            raise GateApplyError("nft could not be started") from exc
        if done.returncode != 0:
            # The table is missing (ratel-gate-nft.service not started) or nft refused the script.
            log_event(log, logging.ERROR, "meter.gate.nft_failed", exit_status=done.returncode)
            raise GateApplyError(f"nft exited with status {done.returncode}")
