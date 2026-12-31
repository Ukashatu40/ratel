"""Entry point for the RatelMeter agent (core-up data mode)."""

from __future__ import annotations

import argparse
import logging
import signal
import sys
import time
from pathlib import Path
from types import FrameType

from common.logging import configure_logging, log_event
from common.timeutil import utc_epoch_now

from .agent import Agent, AgentConfig
from .assignments import HttpAssignmentCache
from .calls import CallAgent, CallAgentConfig, CommandCallSource, StateStore
from .config import CallSettings, GateSettings, Settings
from .counters import CounterReader, NftablesCounterReader, SnapshotCounterReader
from .gate import GateAgent, GateConfig, HttpDataBlocks, NftablesGateApplier, parse_addresses
from .gate.rules import check_family, check_name
from .gate.watch import GateWatch, watch_gate
from .ingest import HttpMeterPoster
from .spool import ReadingStore, Spool

log = logging.getLogger("ratel.meter.main")


def create_counter_reader(settings: Settings) -> CounterReader:
    """A recorded file if one is named (tests, replays); otherwise the live nftables counters.

    There is no fallback to an empty reader: if the counters cannot be read, the tick fails and is
    logged, and no usage is invented for that interval.
    """
    if settings.snapshot_path is not None:
        return SnapshotCounterReader(settings.snapshot_path)
    return NftablesCounterReader(
        nft_path=settings.nft_path,
        family=settings.nft_family,
        table=settings.nft_table,
        up_set=settings.nft_up_set,
        down_set=settings.nft_down_set,
        timeout_seconds=settings.nft_timeout_seconds,
    )


def create_agent(settings: Settings | None = None) -> Agent:
    # The two API keys come from the environment (METER_AGENT_*); there is no built-in default.
    settings = settings or Settings()  # type: ignore[call-arg]
    reader = create_counter_reader(settings)
    cache = HttpAssignmentCache(
        base_url=settings.ratel_link_base_url,
        api_key=settings.ratel_link_api_key,
    )
    poster = HttpMeterPoster(
        base_url=settings.meter_api_base_url,
        api_key=settings.api_key,
    )
    spool_path = settings.spool_dir
    try:
        spool = Spool(spool_path)
    except PermissionError:
        spool_path = Path.home() / ".local/share/ratel-meter/spool"
        spool = Spool(spool_path)

    config = AgentConfig(
        spool_dir=str(spool_path),
        interval_seconds=settings.interval_seconds,
    )
    return Agent(reader, cache, poster, spool, config, ReadingStore(spool_path / "readings"))


def create_call_agent(settings: CallSettings | None = None) -> CallAgent:
    """Call mode: the export command, the poster to /v1/calls, a spool and the state file."""
    settings = settings or CallSettings()  # type: ignore[call-arg]  # the key comes from the environment
    poster = HttpMeterPoster(
        base_url=settings.meter_api_base_url, api_key=settings.api_key, path="/v1/calls"
    )
    spool = Spool(
        settings.spool_dir / "calls"
    )  # its own folder: usage batches and call batches never mix
    return CallAgent(
        CommandCallSource(settings.call_export_command),
        poster,
        spool,
        StateStore(settings.spool_dir / "calls-state"),
        CallAgentConfig(settings.call_settle_seconds, settings.call_open_max_seconds),
        send_live=poster.replace,
    )


def create_gate_agent(settings: GateSettings | None = None) -> GateAgent:
    """Gate mode (ADR 0016): bss-app's list of stopped lines, RatelLink's addresses, and nft.

    Every name and address is checked here, so a bad setting stops the service at start."""
    settings = settings or GateSettings()  # type: ignore[call-arg]  # keys come from the environment
    config = GateConfig(
        mode=settings.gate_mode,
        allowed=parse_addresses(settings.gate_allow_addresses),
        free_portal=settings.gate_free_portal,
        family=check_family(settings.gate_family),
        table=check_name("table", settings.gate_table),
        blocked_set=check_name("blocked set", settings.gate_blocked_set),
        allowed_set=check_name("allowed set", settings.gate_allowed_set),
    )
    return GateAgent(
        HttpDataBlocks(settings.meter_api_base_url, settings.api_key),
        HttpAssignmentCache(
            base_url=settings.ratel_link_base_url, api_key=settings.ratel_link_api_key
        ),
        NftablesGateApplier(
            nft_path=settings.nft_path, timeout_seconds=settings.nft_timeout_seconds
        ),
        config,
    )


def tick_at_start(agent: Agent | CallAgent | GateAgent, aligned: bool) -> bool:
    """Whether the loop ticks the moment it starts, or waits for the next boundary.

    Only the data agent on the clock waits, and only when it resumed from saved readings: a tick
    in the middle of an interval would be labelled with an interval already posted and would
    overwrite it (Agent.wants_immediate_tick).
    """
    return not (aligned and isinstance(agent, Agent) and not agent.wants_immediate_tick())


def run_agent_loop(
    agent: Agent | CallAgent | GateAgent,
    interval_seconds: int = 300,
    aligned: bool = True,
    *,
    gate_watch: GateWatch | None = None,
) -> None:
    running = True

    def handle_signal(sig: int, _frame: FrameType | None) -> None:
        nonlocal running
        log_event(log, logging.INFO, "meter.agent.stopping", signal=sig)
        running = False

    signal.signal(signal.SIGTERM, handle_signal)
    signal.signal(signal.SIGINT, handle_signal)

    log_event(log, logging.INFO, "meter.agent.started", interval=interval_seconds)

    if gate_watch is not None:
        watch_gate(agent.run_once, interval_seconds, gate_watch, lambda: running)
        log_event(log, logging.INFO, "meter.agent.stopped")
        return

    skip_first = not tick_at_start(agent, aligned)
    if skip_first:
        log_event(log, logging.INFO, "meter.agent.waiting_for_boundary")

    while running:
        start_time = utc_epoch_now()
        try:
            if skip_first:
                skip_first = False
            else:
                agent.run_once()
        except Exception as exc:
            log_event(
                log,
                logging.ERROR,
                "meter.agent.tick_error",
                error_type=type(exc).__name__,
            )

        now = utc_epoch_now()
        # Compute sleep duration until next clock-aligned interval
        next_interval = ((start_time // interval_seconds) + 1) * interval_seconds
        sleep_secs = max(1, next_interval - now) if aligned else interval_seconds

        # Sleep in small slices to respond promptly to shutdown signals
        sleep_until = time.time() + sleep_secs
        while running and time.time() < sleep_until:
            time.sleep(min(1.0, sleep_until - time.time()))

    log_event(log, logging.INFO, "meter.agent.stopped")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="RatelMeter agent (data mode on core-up, call mode on the voice VM)"
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Run one measurement tick and exit",
    )
    parser.add_argument(
        "--mode",
        default="data",
        choices=["data", "call", "gate"],
        help="Agent mode (data and gate on core-up, call on voice)",
    )
    args = parser.parse_args(argv if argv is not None else sys.argv[1:])

    if args.mode == "gate":
        gate_settings = GateSettings()  # type: ignore[call-arg]  # keys come from the environment
        configure_logging(gate_settings.log_level)
        gate_agent = create_gate_agent(gate_settings)
        if args.once:
            try:
                gate_agent.run_once()
            except Exception as exc:
                log_event(
                    log, logging.ERROR, "meter.agent.tick_error", error_type=type(exc).__name__
                )
                return 1
            return 0
        watch = None
        if gate_settings.gate_mode == "enforce":
            watch = GateWatch(
                gate_settings.meter_api_base_url, gate_settings.api_key.get_secret_value()
            )
        run_agent_loop(
            gate_agent, gate_settings.gate_interval_seconds, aligned=False, gate_watch=watch
        )
        return 0

    if args.mode == "call":
        call_settings = CallSettings()  # type: ignore[call-arg]  # the key comes from the environment
        configure_logging(call_settings.log_level)
        call_agent = create_call_agent(call_settings)
        if args.once:
            try:
                call_agent.run_once()
            except Exception as exc:
                log_event(
                    log, logging.ERROR, "meter.agent.tick_error", error_type=type(exc).__name__
                )
                return 1
            return 0
        run_agent_loop(call_agent, call_settings.call_interval_seconds, aligned=False)
        return 0

    settings = Settings()  # type: ignore[call-arg]  # the keys come from the environment
    settings.mode = args.mode

    configure_logging(settings.log_level)

    agent = create_agent(settings)
    if args.once:
        try:
            agent.run_once()
        except Exception as exc:
            # Same event as the loop logs, and a non-zero status so a script or a person notices.
            log_event(log, logging.ERROR, "meter.agent.tick_error", error_type=type(exc).__name__)
            return 1
        return 0

    run_agent_loop(agent, interval_seconds=settings.interval_seconds)
    return 0


if __name__ == "__main__":
    sys.exit(main())
